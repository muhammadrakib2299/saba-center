/**
 * Price pulse — the buyers' moves as they land, and what one country is worth (D64, §169).
 *
 * The operator's words: *"show the pricing up and down history, bots pricing up/down — like
 * in the hospital, the heart, live updating."* Two panels, one window:
 *
 * * **Price pulse** — a strip with one lane per active buyer that beats once per move, the
 *   newest at the right edge where *now* is. Two hundred moves a week across sixty countries
 *   on the operator's machine, and until now no screen drew one of them. Fed by
 *   `GET /prices/moves`, refetched the moment the stream says `price.updated`.
 * * **What a country is worth** — the step line per buyer that stood on the Sales page since
 *   **D58**, moved here by request and redrawn on an axis that follows the values: every
 *   move marked ▲ or ▼, a live head at *now*, and the sales made there dotted at the price
 *   paid. The country is the one moving most in the window, the four most active are one
 *   click each, the rest are a list, and a click on a matrix row traces that country.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { LiveState } from "../../api/live";
import { SERIES } from "../../components/charts";
import { countryName } from "../../components/countries";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import {
  Pulse,
  Trace,
  type Beat,
  type Lane,
  type TraceDot,
  type TraceSeries,
} from "../../components/trace";
import {
  EmptyState,
  Flag,
  Panel,
  Pill,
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
  const seconds = Math.max(0, Math.round((now - t) / 1000));
  if (seconds < 60) return `${seconds}s ago`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)}h ago`;
  return `${Math.round(seconds / 86400)}d ago`;
}

function whenLabel(at: string): string {
  return new Date(at).toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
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
  // *Now* is the right edge of both charts; it has to move even when nothing else does.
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

  const lanes = useMemo<Lane[]>(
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

  const beats = useMemo<Beat[]>(
    () =>
      (moves.data ?? []).map((move) => ({
        lane: move.buyer,
        t: Date.parse(move.at),
        from: move.from_cents,
        to: move.to_cents,
        label: `${move.display_name} · ${move.country_name ?? move.country_iso.toUpperCase()}`,
        hint: `${whenLabel(move.at)} · ${move.source}`,
      })),
    [moves.data],
  );

  /* Which country: the one chosen, else the one moving most in the window, else the one we
     hold the most stock in. The four most active are chips; a chosen country that is not
     among them takes the fourth chip so the pressed state is always visible. */
  const moveCount = useMemo(() => {
    const map = new Map<string, number>();
    for (const move of moves.data ?? []) {
      map.set(move.country_iso, (map.get(move.country_iso) ?? 0) + 1);
    }
    return map;
  }, [moves.data]);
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
  const series = useMemo<TraceSeries[]>(
    () =>
      (history.data?.series ?? []).map((row) => ({
        key: row.buyer,
        label: row.display_name,
        color: laneColor.get(row.buyer),
        points: row.points.map((point) => ({ t: Date.parse(point.at), value: point.price_cents })),
      })),
    [history.data, laneColor],
  );
  const dots = useMemo<TraceDot[]>(
    () =>
      (history.data?.sales ?? []).map((sale) => ({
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
      })),
    [history.data],
  );

  const newest = beats[0];
  const biggest = beats.reduce<Beat | null>(
    (best, beat) =>
      !best || Math.abs(beat.to - beat.from) > Math.abs(best.to - best.from) ? beat : best,
    null,
  );
  const windowLabel = WINDOWS.find((entry) => entry.value === window)?.label ?? window;
  const isLive = live === "live";

  return (
    <div ref={anchor} className="flex flex-col gap-3">
      <Panel
        title="Price pulse"
        icon={<Icon.Up size={13} {...ICON} />}
        hint="every move a buyer made, as it lands — a rise beats up in green, a cut down in red"
        rise={1}
        loading={moves.isLoading || buyers.isLoading}
        busy={moves.isFetching}
        error={moves.error}
        onRetry={() => moves.refetch()}
        skeleton={<SkeletonChart height={106} />}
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
          <span className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <span>
              <strong className="font-mono tabular-nums text-ink">{beats.length}</strong> move
              {beats.length === 1 ? "" : "s"} in {windowLabel}
            </span>
            {newest && (
              <span>
                newest{" "}
                <span className="text-ink">{newest.label}</span>{" "}
                <Move beat={newest} /> <span className="text-faint">{ago(newest.t, now)}</span>
              </span>
            )}
            {biggest && biggest !== newest && (
              <span>
                biggest <span className="text-ink">{biggest.label}</span> <Move beat={biggest} />{" "}
                <span className="text-faint">{ago(biggest.t, now)}</span>
              </span>
            )}
            {beats.length === 0 && moves.data && (
              <span className="text-faint">no buyer moved a price in this window — every lane is flat</span>
            )}
          </span>
        }
      >
        {lanes.length === 0 ? (
          <EmptyState title="No active buyer" hint="Activate a buyer on the Buyers page." compact />
        ) : (
          <Pulse lanes={lanes} beats={beats} from={from} to={now} live={isLive} format={money} />
        )}
      </Panel>

      <Panel
        title={iso ? `What ${countryName(iso)} is worth` : "What a country is worth"}
        icon={<Icon.Prices size={13} {...ICON} />}
        hint="each buyer's price as a line, every move marked, live at the right edge — dots are sales, at the price paid"
        rise={2}
        loading={history.isLoading && iso !== null}
        busy={history.isFetching}
        error={history.error}
        onRetry={() => history.refetch()}
        skeleton={<SkeletonChart height={170} />}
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
                      className={cx(
                        "font-mono tabular-nums",
                        row.change_cents > 0 ? "text-good" : "text-bad",
                      )}
                      title={
                        row.changed_at
                          ? `last moved ${new Date(row.changed_at).toLocaleString()}`
                          : undefined
                      }
                    >
                      {row.change_cents > 0 ? "▲" : "▼"} {money(Math.abs(row.change_cents))}
                      {row.changed_at ? ` · ${ago(Date.parse(row.changed_at), now)}` : ""}
                    </span>
                  ) : (
                    <span className="text-faint">flat over {windowLabel}</span>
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
          <EmptyState title="No country priced yet" hint="Refresh to ask every buyer." compact />
        ) : history.data && series.length === 0 ? (
          <EmptyState
            title={`No price on record for ${countryName(iso)}`}
            hint="No buyer has published a price for it in this window."
            compact
          />
        ) : history.data ? (
          <Trace
            series={series}
            dots={dots}
            height={170}
            format={money}
            from={Math.min(from, Date.parse(history.data.since))}
            to={now}
            live={isLive}
          />
        ) : null}
      </Panel>
    </div>
  );
}

/** A move as words: from → to, coloured by direction. */
function Move({ beat }: { beat: Beat }) {
  const up = beat.to > beat.from;
  return (
    <span className="font-mono tabular-nums">
      <span className="text-muted">{money(beat.from)}</span>
      <span className="mx-0.5 text-faint">→</span>
      <span className={cx("font-semibold", up ? "text-good" : "text-bad")}>
        {up ? "▲" : "▼"} {money(beat.to)}
      </span>
    </span>
  );
}
