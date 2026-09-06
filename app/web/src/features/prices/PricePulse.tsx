/**
 * Price moves, and what one country is worth (D64, D67, §169, §172).
 *
 * The operator's first words were *"the bots' prices up and down, like the heart monitor in a
 * hospital, live updating"*; the strip that tried to be one — a spike per move on a flat line
 * — was, in their second words, *"messy, boring, unreadable"*. Three hundred moves a week on
 * four lines is a smear. What reads is the standard pair:
 *
 * * **Price moves** — a feed: the newest move at the top, one line each — buyer, country, the
 *   new price stamped ▲ green or ▼ red, the old one struck through, the difference, how long
 *   ago — with a count per buyer and a bar per day above it. A click traces that country.
 *   Fed by `GET /prices/moves`, refetched the moment the stream says `price.updated`, so a
 *   move lands here within seconds.
 * * **What a country is worth** — a trading chart (`PriceChart`, lightweight-charts): one
 *   stepped line per buyer, the last price labelled on the scale, an arrow at every move,
 *   a crosshair that names every buyer's price at the hovered moment, zoom and pan. The
 *   country is the one moving most in the window; the four most active are chips, the rest a
 *   list, and a click on a matrix row or on a move traces that country.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { api, type PriceMove } from "../../api/client";
import type { LiveState } from "../../api/live";
import { Bars, SERIES } from "../../components/charts";
import { countryName } from "../../components/countries";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { PriceChart, type ChartSeries } from "../../components/PriceChart";
import {
  EmptyState,
  Flag,
  Panel,
  Pill,
  RelativeTime,
  Segmented,
  SkeletonChart,
  cx,
  money,
  selectClass,
  useTicker,
} from "../../components/ui";

const WINDOWS = [
  { value: "24", label: "24h", title: "The last twenty-four hours" },
  { value: "168", label: "7d", title: "The last seven days" },
  { value: "720", label: "30d", title: "The last thirty days" },
  { value: "2160", label: "90d", title: "The last ninety days" },
] as const;
type Window = (typeof WINDOWS)[number]["value"];

/** The feed's state, as a dot: live, reconnecting, or plain polling. */
export function LiveDot({ state }: { state: LiveState }) {
  const tone = state === "live" ? "good" : state === "reconnecting" ? "warn" : "neutral";
  const word = state === "live" ? "live" : state === "reconnecting" ? "reconnecting" : "polling";
  return (
    <Pill
      value={word}
      kind="plain"
      size="sm"
      dot
      tone={tone}
      title={
        state === "live"
          ? "A price the server reads is on this screen within seconds"
          : state === "reconnecting"
            ? "The live feed dropped; the page still refreshes every thirty seconds"
            : "Refreshing every thirty seconds"
      }
    />
  );
}

function ago(t: number, now: number): string {
  const s = Math.max(0, Math.round((now - t) / 1000));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
}

/** Moves per bucket — an hour inside two days, a day inside a month, a week beyond. */
function buckets(moves: PriceMove[], from: number, to: number) {
  const span = to - from;
  const size = span <= 48 * 3_600_000 ? 3_600_000 : span <= 31 * 86_400_000 ? 86_400_000 : 7 * 86_400_000;
  const count = Math.max(1, Math.ceil(span / size));
  const rows = Array.from({ length: count }, (_, index) => ({
    start: from + index * size,
    up: 0,
    down: 0,
  }));
  for (const move of moves) {
    const index = Math.floor((Date.parse(move.at) - from) / size);
    if (index < 0 || index >= count) continue;
    if (move.direction === "up") rows[index].up += 1;
    else rows[index].down += 1;
  }
  return rows.map((row) => {
    const label =
      size === 3_600_000
        ? new Date(row.start).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })
        : new Date(row.start).toLocaleDateString(undefined, { day: "numeric", month: "short" });
    return {
      label,
      value: row.up + row.down,
      hint: `${label}: ${row.up + row.down} move(s) · ▲ ${row.up} · ▼ ${row.down}`,
    };
  });
}

export function PricePulse({
  countries,
  country,
  onCountry,
  live,
}: {
  /** Every country the matrix knows, with the stock we hold there. */
  countries: { iso: string; stock: number }[];
  /** The country the operator chose — here, or by clicking a matrix row. `null` follows the moves. */
  country: string | null;
  onCountry: (iso: string) => void;
  live: LiveState;
}) {
  useTicker(30_000);
  const [window, setWindow] = useState<Window>("168");
  const hours = Number(window);
  const days = Math.max(1, Math.round(hours / 24));
  const now = Date.now();
  const from = now - hours * 3_600_000;
  const anchor = useRef<HTMLDivElement>(null);

  const buyers = useQuery({ queryKey: ["buyers"], queryFn: () => api.buyers() });
  const moves = useQuery({
    queryKey: ["price-moves", hours],
    queryFn: () => api.priceMoves(hours, 600),
    // The stream invalidates this on every `price.updated`; the minute is the fallback.
    refetchInterval: 60_000,
  });

  const lanes = useMemo(
    () =>
      (buyers.data ?? [])
        .filter((buyer) => buyer.active)
        .map((buyer, index) => ({
          key: buyer.key,
          label: buyer.display_name,
          color: SERIES[index % SERIES.length],
        })),
    [buyers.data],
  );
  const laneColor = useMemo(() => new Map(lanes.map((lane) => [lane.key, lane.color])), [lanes]);
  const list = useMemo(
    () => (moves.data ?? []).filter((move) => Date.parse(move.at) >= from),
    [moves.data, from],
  );
  const ups = list.filter((move) => move.direction === "up").length;
  const perBuyer = lanes.map((lane) => ({
    ...lane,
    up: list.filter((move) => move.buyer === lane.key && move.direction === "up").length,
    down: list.filter((move) => move.buyer === lane.key && move.direction === "down").length,
  }));

  /* Which country: the one chosen, else the one moving most in the window, else the one we
     hold the most stock in. The four most active are chips; a chosen country that is not
     among them takes the fourth chip so the pressed state is always visible. */
  const moveCount = useMemo(() => {
    const map = new Map<string, number>();
    for (const move of list) map.set(move.country_iso, (map.get(move.country_iso) ?? 0) + 1);
    return map;
  }, [list]);
  const ranked = useMemo(
    () =>
      [...countries].sort(
        (a, b) =>
          (moveCount.get(b.iso) ?? 0) - (moveCount.get(a.iso) ?? 0) ||
          b.stock - a.stock ||
          countryName(a.iso).localeCompare(countryName(b.iso)),
      ),
    [countries, moveCount],
  );
  const iso = country ?? ranked[0]?.iso ?? null;
  const top = ranked.slice(0, 4);
  const chosen = iso ? ranked.find((row) => row.iso === iso) : undefined;
  const chips = chosen && !top.some((row) => row.iso === iso) ? [...top.slice(0, 3), chosen] : top;

  useEffect(() => {
    if (country) anchor.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [country]);

  const history = useQuery({
    queryKey: ["price-history", iso, days, ""],
    queryFn: () => api.priceHistory(iso as string, days),
    enabled: iso !== null,
  });
  const series = useMemo<ChartSeries[]>(
    () =>
      (history.data?.series ?? []).map((row, index) => ({
        key: row.buyer,
        label: row.display_name,
        color: laneColor.get(row.buyer) ?? SERIES[(lanes.length + index) % SERIES.length],
        points: row.points.map((point) => ({ t: Date.parse(point.at), value: point.price_cents })),
      })),
    [history.data, laneColor, lanes.length],
  );

  const newest = list[0];
  const windowLabel = WINDOWS.find((entry) => entry.value === window)?.label ?? window;
  const histogram = useMemo(() => buckets(list, from, now), [list, from, now]);

  return (
    <div ref={anchor} className="grid grid-cols-1 gap-3 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
      {/* A fixed height for both, at the operator's request: the feed grew with its list and
          the page with it. The feed scrolls inside its own body; the chart fills its own.
          300px, down from 440: on the operator's screen the pair took most of the viewport
          and the matrix — the page's reason — sat under the fold (§176). */}
      <Panel
        title="Price moves"
        icon={<Icon.Up size={13} {...ICON} />}
        hint="every move a buyer made, newest first — click one to trace its country"
        rise={1}
        fill
        scroll
        className="h-[300px]"
        bodyClassName="p-0"
        loading={moves.isLoading || buyers.isLoading}
        busy={moves.isFetching}
        error={moves.error}
        onRetry={() => moves.refetch()}
        skeleton={<SkeletonChart height={200} />}
        actions={
          <span className="flex items-center gap-2">
            <LiveDot state={live} />
            <Segmented
              size="sm"
              ariaLabel="Window"
              value={window}
              onChange={setWindow}
              options={WINDOWS.map((entry) => ({
                value: entry.value,
                label: entry.label,
                title: entry.title,
              }))}
            />
          </span>
        }
        footer={
          newest ? (
            <span>
              newest <span className="text-ink">{newest.display_name}</span> ·{" "}
              {newest.country_name ?? newest.country_iso.toUpperCase()}{" "}
              <MoveWord move={newest} /> <span className="text-faint">{ago(Date.parse(newest.at), now)}</span>
            </span>
          ) : (
            <span className="text-faint">No buyer moved a price in this window.</span>
          )
        }
      >
        <div className="sticky top-0 z-[1] border-b border-line bg-surface px-3 pb-1.5 pt-2">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px]">
            <span>
              <strong className="font-mono tabular-nums text-ink">{list.length}</strong>{" "}
              <span className="text-muted">
                move{list.length === 1 ? "" : "s"} in {windowLabel}
              </span>
            </span>
            <span className="font-mono tabular-nums">
              <span className="text-good">▲ {ups}</span>{" "}
              <span className="text-bad">▼ {list.length - ups}</span>
            </span>
            {perBuyer.map((lane) => (
              <span
                key={lane.key}
                className="inline-flex items-center gap-1 rounded-[5px] border border-line px-1.5 py-[1px] text-[11px]"
                title={`${lane.label}: ${lane.up} rise(s), ${lane.down} cut(s) in ${windowLabel}`}
              >
                <span className="h-[7px] w-[7px] rounded-full" style={{ background: lane.color }} />
                <span className="text-muted">{lane.label}</span>
                <span className="font-mono tabular-nums text-good">▲{lane.up}</span>
                <span className="font-mono tabular-nums text-bad">▼{lane.down}</span>
              </span>
            ))}
          </div>
          {list.length > 0 && (
            <div className="mt-2">
              <Bars data={histogram} height={40} format={(n) => `${n}`} emptyLabel="No moves" />
            </div>
          )}
        </div>

        {list.length === 0 ? (
          <EmptyState
            title="Nothing moved"
            hint="Every buyer's price held for the whole window. A wider window is one click away."
            compact
          />
        ) : (
          <ul>
            {list.map((move) => {
              const up = move.direction === "up";
              const delta = move.to_cents - move.from_cents;
              return (
                <li key={`${move.buyer}:${move.country_iso}:${move.at}:${move.to_cents}`} className="rise">
                  <button
                    type="button"
                    onClick={() => onCountry(move.country_iso)}
                    title={`Trace ${move.country_name ?? move.country_iso.toUpperCase()} — read from the ${move.source} at ${new Date(move.at).toLocaleString()}`}
                    className={cx(
                      "press flex w-full items-center gap-2 border-b border-line px-3 py-1.5 text-left text-[12px] hover:bg-sunken last:border-0",
                      iso === move.country_iso && "bg-sunken",
                    )}
                  >
                    <span
                      className="h-[8px] w-[8px] shrink-0 rounded-full"
                      style={{ background: laneColor.get(move.buyer) ?? "var(--c-neutral)" }}
                    />
                    <span className="w-[88px] shrink-0 truncate text-muted">{move.display_name}</span>
                    <Flag iso={move.country_iso} />
                    <span className="min-w-0 flex-1 truncate text-ink">
                      {move.country_name ?? move.country_iso.toUpperCase()}
                    </span>
                    <Pill value={`${up ? "▲" : "▼"} ${money(move.to_cents)}`} kind="plain" size="sm" tone={up ? "good" : "bad"} />
                    <span className="font-mono text-[11px] tabular-nums text-faint line-through">
                      {money(move.from_cents)}
                    </span>
                    <span className={cx("w-[52px] shrink-0 text-right font-mono text-[11px] tabular-nums", up ? "text-good" : "text-bad")}>
                      {up ? "+" : "−"}
                      {money(Math.abs(delta))}
                    </span>
                    <span className="w-[54px] shrink-0 text-right text-[10.5px] text-faint">
                      <RelativeTime value={move.at} />
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </Panel>

      <Panel
        title={iso ? `What ${countryName(iso)} is worth` : "What a country is worth"}
        icon={<Icon.Prices size={13} {...ICON} />}
        hint="each buyer's price as a stepped line, an arrow at every move — hover for the values, scroll to zoom, drag to pan"
        rise={2}
        fill
        className="h-[300px]"
        bodyClassName="p-2"
        loading={history.isLoading && iso !== null}
        busy={history.isFetching}
        error={history.error}
        onRetry={() => history.refetch()}
        skeleton={<SkeletonChart height={320} />}
        actions={
          chips.length > 0 && (
            <span className="flex items-center gap-2">
              <Segmented
                size="sm"
                ariaLabel="Country"
                value={iso ?? ""}
                onChange={onCountry}
                options={chips.map((row) => ({
                  value: row.iso,
                  label: (
                    <span className="inline-flex items-center gap-1">
                      <Flag iso={row.iso} />
                      {row.iso.toUpperCase()}
                    </span>
                  ),
                  title: `${countryName(row.iso)} · ${moveCount.get(row.iso) ?? 0} move(s) in ${windowLabel} · ${row.stock} in stock`,
                  count: moveCount.get(row.iso) ?? 0,
                }))}
              />
              {ranked.length > chips.length && (
                <select
                  className={cx(selectClass, "h-[26px] w-[170px] py-0 text-[11.5px]")}
                  value={iso ?? ""}
                  onChange={(event) => onCountry(event.target.value)}
                  aria-label="Another country"
                >
                  {ranked.map((row) => (
                    <option key={row.iso} value={row.iso}>
                      {countryName(row.iso)}
                      {moveCount.get(row.iso) ? ` · ${moveCount.get(row.iso)} moves` : ""}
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
                <span key={row.buyer} className="inline-flex items-center gap-1.5">
                  <span
                    aria-hidden="true"
                    className="inline-block h-[3px] w-3 rounded-full"
                    style={{ background: laneColor.get(row.buyer) ?? "var(--c-neutral)" }}
                  />
                  {row.display_name}{" "}
                  <span className="font-mono tabular-nums text-ink">
                    {row.current_cents !== null ? money(row.current_cents) : "—"}
                  </span>
                  {row.change_cents ? (
                    <span
                      className={cx("font-mono tabular-nums", row.change_cents > 0 ? "text-good" : "text-bad")}
                      title={row.changed_at ? `last moved ${new Date(row.changed_at).toLocaleString()}` : undefined}
                    >
                      {row.change_cents > 0 ? "▲" : "▼"} {money(Math.abs(row.change_cents))}
                      {row.changed_at ? ` · ${ago(Date.parse(row.changed_at), now)}` : ""}
                    </span>
                  ) : (
                    <span className="text-faint">flat over {windowLabel}</span>
                  )}
                </span>
              ))}
              {(history.data.sales.length ?? 0) > 0 && (
                <span className="text-faint">
                  {history.data.sales.length} sale{history.data.sales.length === 1 ? "" : "s"} made here in {windowLabel} — the Sales page has them
                </span>
              )}
            </span>
          ) : undefined
        }
      >
        {iso === null ? (
          <EmptyState title="No country priced yet" hint="Refresh to ask every buyer." compact />
        ) : history.data && series.length === 0 ? (
          <EmptyState
            title={`No price on record for ${countryName(iso)}`}
            hint="No buyer has published a price for it in this window."
            compact
          />
        ) : history.data ? (
          <PriceChart
            series={series}
            from={Math.min(from, Date.parse(history.data.since))}
            to={now}
            fitKey={`${iso}:${window}`}
          />
        ) : null}
      </Panel>
    </div>
  );
}

/** A move as words: the arrow and the new price in its colour, the old price beside it. */
function MoveWord({ move }: { move: PriceMove }) {
  const up = move.direction === "up";
  return (
    <span className="font-mono tabular-nums">
      <span className={cx("font-semibold", up ? "text-good" : "text-bad")}>
        {up ? "▲" : "▼"} {money(move.to_cents)}
      </span>{" "}
      <span className="text-faint line-through">{money(move.from_cents)}</span>
    </span>
  );
}
