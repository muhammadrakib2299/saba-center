/**
 * The price chart, drawn by TradingView's lightweight-charts (D67, §172).
 *
 * The operator's verdict on the hand-drawn trace was *"messy, boring, unreadable — use a modern
 * dynamic standard"*, and the standard for a price over time is a trading chart: a price scale
 * on the right with the last value labelled per line, a time scale that reads dates and
 * clock times, a crosshair that names every line's value at the hovered moment, wheel-zoom
 * and drag-pan, and a step per move. Hand-drawing all of that well is a library's worth of
 * work, so this is the one chart in the app that is not `charts.tsx`.
 *
 * What stays the house's: the theme. The library paints a canvas, so it cannot inherit CSS
 * variables; this component reads them at mount and again whenever `data-theme` or the
 * system scheme changes, and repaints. Flat fills only. Prices are integer cents; the
 * formatter is the app's own `money`.
 */

import { useEffect, useRef, useState } from "react";
import {
  ColorType,
  CrosshairMode,
  LineSeries,
  LineStyle,
  LineType,
  createChart,
  createSeriesMarkers,
  type IChartApi,
  type ISeriesApi,
  type ISeriesMarkersPluginApi,
  type MouseEventParams,
  type SeriesMarker,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";

import { cx, money } from "./ui";

export type ChartSeries = {
  key: string;
  label: string;
  /** A colour, or a `var(--c-…)` token — resolved against the current theme. */
  color: string;
  /** Epoch milliseconds and integer cents, in time order. A value holds until the next point. */
  points: { t: number; value: number }[];
};

type Entry = {
  line: ISeriesApi<"Line">;
  markers: ISeriesMarkersPluginApi<Time>;
  label: string;
  color: string;
};

type Tip = {
  x: number;
  y: number;
  when: string;
  rows: { label: string; color: string; value: number }[];
};

function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/** `var(--c-good)` → the current theme's colour; anything else as given. */
function resolveColor(color: string): string {
  const match = /^var\((--[\w-]+)\)$/.exec(color.trim());
  return match ? cssVar(match[1]) || "#888" : color;
}

/** Room above and below the lines for the move markers — an arrow and its price, about 46px
 *  each way — as a share of the pane's height.
 *
 *  It was a fixed 14%: 33px on the Prices page's 260px chart, so the price over a fall from the
 *  week's high (an arrow drawn *above* the line) was cut off by the top of the pane, and the one
 *  under a rise from the low by the time axis. A share has to follow the height to stay a
 *  number of pixels. */
function scaleMargins(height: number) {
  const share = height > 0 ? Math.min(0.3, 46 / height) : 0.14;
  return { top: Math.max(0.14, share), bottom: Math.max(0.14, share) };
}

function themed(height = 0) {
  return {
    layout: {
      background: { type: ColorType.Solid, color: "transparent" },
      textColor: cssVar("--c-muted") || "gray",
      // The canvas takes a number, so the step is read from the scale like the colours are.
      fontSize: parseFloat(cssVar("--text-xs")) || 11,
      fontFamily: getComputedStyle(document.body).fontFamily,
      attributionLogo: false,
    },
    grid: {
      vertLines: { color: cssVar("--c-line") || "silver", style: LineStyle.Dotted },
      horzLines: { color: cssVar("--c-line") || "silver", style: LineStyle.Solid },
    },
    crosshair: {
      mode: CrosshairMode.Normal,
      vertLine: {
        color: cssVar("--c-line-strong") || "gray",
        labelBackgroundColor: cssVar("--c-ink") || "black",
      },
      horzLine: {
        color: cssVar("--c-line-strong") || "gray",
        labelBackgroundColor: cssVar("--c-ink") || "black",
      },
    },
    rightPriceScale: {
      borderColor: cssVar("--c-line") || "silver",
      scaleMargins: scaleMargins(height),
    },
    timeScale: {
      borderColor: cssVar("--c-line") || "silver",
      timeVisible: true,
      secondsVisible: false,
      rightOffset: 6,
    },
  };
}

const seconds = (ms: number) => Math.floor(ms / 1000) as UTCTimestamp;

/** The points the line is drawn through: every move, and a carried-forward point on each grid
 *  step between moves, so the crosshair has a value to name on any day rather than only on
 *  the days a price moved. Strictly ascending, one per second.
 *
 *  `shared` is every other line's moves as well. Each line needs a point at every moment any line
 *  moved: the chart's time scale is one list of moments for all its lines, and a marker placed at
 *  a moment its own line has no point for is drawn against the wrong line — or, where no line has
 *  one, off the top of the pane. With two buyers on one country, every arrow sat on the line added
 *  last, and a fall on the other line printed its price above the chart. */
function densify(
  points: { t: number; value: number }[],
  from: number,
  to: number,
  stepMs: number,
  shared: Iterable<number> = [],
): { time: UTCTimestamp; value: number }[] {
  const sorted = [...points].sort((a, b) => a.t - b.t);
  if (!sorted.length) return [];
  const times = new Set<number>(sorted.map((p) => seconds(p.t)));
  for (const time of shared) times.add(time);
  for (let t = from; t <= to; t += stepMs) times.add(seconds(t));
  times.add(seconds(to));
  const out: { time: UTCTimestamp; value: number }[] = [];
  let index = 0;
  let value: number | null = null;
  for (const time of [...times].sort((a, b) => a - b)) {
    while (index < sorted.length && seconds(sorted[index].t) <= time) {
      value = sorted[index].value;
      index += 1;
    }
    if (value !== null) out.push({ time: time as UTCTimestamp, value });
  }
  return out;
}

/** An arrow at every move: up in green under the point, down in red above it, the new price
 *  beside it. */
function markersOf(
  points: { t: number; value: number }[],
  from: number,
  good: string,
  bad: string,
): SeriesMarker<Time>[] {
  const sorted = [...points].sort((a, b) => a.t - b.t);
  const out: SeriesMarker<Time>[] = [];
  for (let i = 1; i < sorted.length; i++) {
    const prev = sorted[i - 1].value;
    const next = sorted[i].value;
    if (next === prev || sorted[i].t < from) continue;
    const up = next > prev;
    out.push({
      time: seconds(sorted[i].t),
      position: up ? "belowBar" : "aboveBar",
      shape: up ? "arrowUp" : "arrowDown",
      color: up ? good : bad,
      text: money(next),
      size: 1,
    });
  }
  return out;
}

export function PriceChart({
  series,
  from,
  to,
  height,
  fitKey,
  className,
}: {
  series: ChartSeries[];
  /** The window, epoch milliseconds. The chart fits to it when `fitKey` changes. */
  from: number;
  to: number;
  /** A fixed height; without one the chart fills its container, which must have a height. */
  height?: number;
  /** Change this to refit the view — a new country, a new window. A refetch leaves the view alone. */
  fitKey: string;
  className?: string;
}) {
  const host = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const entries = useRef<Map<string, Entry>>(new Map());
  const [tip, setTip] = useState<Tip | null>(null);

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const chart = createChart(el, {
      autoSize: true,
      ...themed(el.clientHeight),
      localization: {
        priceFormatter: (price: number) => money(Math.round(price)),
        timeFormatter: (time: Time) =>
          new Date(Number(time) * 1000).toLocaleString(undefined, {
            day: "numeric",
            month: "short",
            hour: "2-digit",
            minute: "2-digit",
          }),
      },
      handleScroll: true,
      handleScale: true,
    });
    chartRef.current = chart;

    const onMove = (param: MouseEventParams) => {
      if (!param.point || param.time === undefined || !el) {
        setTip(null);
        return;
      }
      const rows: Tip["rows"] = [];
      for (const entry of entries.current.values()) {
        const data = param.seriesData.get(entry.line) as { value?: number } | undefined;
        if (data && typeof data.value === "number") {
          rows.push({ label: entry.label, color: entry.color, value: data.value });
        }
      }
      if (!rows.length) {
        setTip(null);
        return;
      }
      setTip({
        x: param.point.x,
        y: param.point.y,
        when: new Date(Number(param.time) * 1000).toLocaleString(undefined, {
          day: "numeric",
          month: "short",
          hour: "2-digit",
          minute: "2-digit",
        }),
        rows,
      });
    };
    chart.subscribeCrosshairMove(onMove);

    // The theme is a canvas repaint here, not a CSS cascade.
    const repaint = () => {
      chart.applyOptions(themed(el.clientHeight));
      for (const entry of entries.current.values()) {
        const color = resolveColor(entry.color);
        entry.line.applyOptions({ color, priceLineColor: color });
      }
    };
    const observer = new MutationObserver(repaint);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    media.addEventListener("change", repaint);
    // The marker room is in pixels, so it is re-measured whenever the pane's height moves.
    const resized = new ResizeObserver(() =>
      chart.applyOptions({ rightPriceScale: { scaleMargins: scaleMargins(el.clientHeight) } }),
    );
    resized.observe(el);

    return () => {
      resized.disconnect();
      media.removeEventListener("change", repaint);
      observer.disconnect();
      chart.unsubscribeCrosshairMove(onMove);
      for (const entry of entries.current.values()) entry.markers.detach();
      entries.current.clear();
      chart.remove();
      chartRef.current = null;
    };
  }, []);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    const wanted = new Set(series.map((entry) => entry.key));
    for (const [key, entry] of [...entries.current.entries()]) {
      if (!wanted.has(key)) {
        entry.markers.detach();
        chart.removeSeries(entry.line);
        entries.current.delete(key);
      }
    }
    const good = cssVar("--c-good") || "green";
    const bad = cssVar("--c-bad") || "red";
    const span = Math.max(1, to - from);
    const step = span <= 48 * 3_600_000 ? 3_600_000 : 86_400_000;
    const shared = new Set<number>();
    for (const entry of series) for (const point of entry.points) shared.add(seconds(point.t));
    for (const entry of series) {
      const color = resolveColor(entry.color);
      let current = entries.current.get(entry.key);
      if (!current) {
        const line = chart.addSeries(LineSeries, {
          color,
          lineWidth: 2,
          lineType: LineType.WithSteps,
          title: entry.label,
          lastValueVisible: true,
          priceLineVisible: true,
          priceLineColor: color,
          priceLineStyle: LineStyle.Dotted,
          crosshairMarkerVisible: true,
          priceFormat: { type: "custom", formatter: (price: number) => money(Math.round(price)), minMove: 1 },
        });
        current = { line, markers: createSeriesMarkers(line, []), label: entry.label, color: entry.color };
        entries.current.set(entry.key, current);
      } else {
        current.label = entry.label;
        current.color = entry.color;
        current.line.applyOptions({ color, priceLineColor: color, title: entry.label });
      }
      current.line.setData(densify(entry.points, from, to, step, shared));
      current.markers.setMarkers(markersOf(entry.points, from, good, bad));
    }
  }, [series, from, to]);

  useEffect(() => {
    chartRef.current?.timeScale().fitContent();
  }, [fitKey]);

  return (
    <div className={cx("relative w-full", !height && "h-full", className)} style={height ? { height } : undefined}>
      <div ref={host} className="absolute inset-0" />
      {tip && (
        <div
          className="pop pointer-events-none absolute z-10 whitespace-nowrap px-2 py-1 text-xs leading-tight"
          style={{
            left: tip.x > (host.current?.clientWidth ?? 0) - 160 ? undefined : tip.x + 12,
            right: tip.x > (host.current?.clientWidth ?? 0) - 160 ? (host.current?.clientWidth ?? 0) - tip.x + 12 : undefined,
            top: Math.max(0, tip.y - 12),
          }}
        >
          <span className="block text-muted">{tip.when}</span>
          {tip.rows.map((row) => (
            <span key={row.label} className="block">
              <span
                aria-hidden="true"
                className="mr-1 inline-block h-[3px] w-2.5 rounded-full align-middle"
                style={{ background: resolveColor(row.color) }}
              />
              <span className="text-muted">{row.label}</span>{" "}
              <span className="font-semibold text-ink">{money(row.value)}</span>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
