/**
 * Charts, drawn by hand in SVG.
 *
 * No charting library here: a handful of shapes cover everything this app shows, and every one
 * of them (the one exception is the price chart, `PriceChart.tsx`, drawn by lightweight-charts —
 * D67)
 * inherits the theme through CSS variables — which a canvas-based library would not, so it
 * would need its own palette kept in step with this one.
 *
 * What makes them read as finished rather than sketched:
 *
 * * **They draw themselves in when what they show changes** — another range, a new day's
 *   figure — and not because the page opened (§254). Bars grow from the axis, lines write on,
 *   400ms, once. Every chart on the Dashboard drew itself on every visit, which is an entrance
 *   per chart; the first data a chart is given is now drawn still (`useRedraw`).
 * * **Hover is a real reading.** A crosshair and a value box, because "roughly 60" is not
 *   what anyone came to the screen for.
 * * **Flat fills only.** No gradients anywhere, per the house rule; an area chart uses a
 *   solid tint token instead of fading one.
 * * **They measure their container**, so a panel that is 380px on a laptop and 900px on the
 *   operator's monitor is drawn correctly in both.
 */

import type { ReactNode } from "react";
import { useRef, useState } from "react";

import { cx, money, screenOpening, useWidth } from "./ui";
import { Tooltip } from "./tooltip";

/** The series palette. Flat tokens, ordered so neighbouring series stay distinguishable
 *  for the common kinds of colour blindness. */
export const SERIES = [
  "var(--c-accent)",
  "var(--c-good)",
  "var(--c-warn)",
  "var(--c-info)",
  "var(--c-bad)",
  "var(--c-neutral)",
];

export type Point = {
  label: string;
  value: number;
  /** The stable key behind the label, when the two differ.
   *
   *  A slice is drawn by its `label` and acted on by what it *is*. While those were the
   *  same string, every caller had to print the database's own word — which is how the
   *  Dashboard's donut came to say "Quarantined" about accounts the rest of the app calls
   *  *set aside*. Give the point a name to show and an id to click, and neither has to
   *  compromise. */
  id?: string;
  hint?: string;
  /** What to print instead of `format(value)`.
   *
   * A bar is a quantity, but the number beside it is a *claim*. Where a zero means "not
   * known" rather than "nothing" — a buyer that confirms sales without ever naming an
   * amount — printing `$0.00` states something false, and this is how the caller says so. */
  display?: string;
};

/* ===================================================================== redraw */

/** What a chart shows, as one string: a change in it is a change worth drawing. */
function signatureOf(data: readonly { label: string; value: number }[]): string {
  return data.map((point) => `${point.label}=${point.value}`).join("|");
}

/** Whether a chart has anything to show yet. A chart handed zeros while its data loads has
 *  not been seen: its first picture is the first one with a figure in it. */
function hasValue(data: readonly { value: number }[]): boolean {
  return data.some((point) => point.value !== 0);
}

/** Whether to draw the chart in, and the key to draw it under (§254).
 *
 *  Whatever a chart shows while its screen is opening (`screenOpening`) is drawn still, however
 *  often its data settles in that time — the page opening is not news. After that, a drawing that
 *  appears or changes is drawn in, re-mounted under a new key so the entrance plays each time:
 *  the operator asked for another range, or a figure moved, and the chart shows that it heard.
 *  A chart re-mounted for the new range keeps the rule, because the rule is the screen's clock,
 *  not the chart's memory. */
function useRedraw(signature: string, ready: boolean): { animate: boolean; key: string } {
  const seen = useRef<{ signature: string; still: boolean } | null>(null);
  const opening = screenOpening();
  if (ready && (seen.current === null || (opening && seen.current.still))) {
    seen.current = { signature, still: opening };
  }
  const animate = seen.current !== null && (!seen.current.still || signature !== seen.current.signature);
  return { animate, key: signature };
}

/** A line that writes itself on: a dash as long as the path, slid into place (`.draw`). */
const WRITE_ON = { className: "draw", pathLength: 1, strokeDasharray: 1, strokeDashoffset: 1 } as const;

/* ==================================================================== tooltip */

export function Tip({ x, y, width, children }: { x: number; y: number; width: number; children: ReactNode }) {
  // Keep the box inside the plot: at the right-hand edge it flips to the other side.
  const flip = x > width - 110;
  return (
    <div
      className="pop pointer-events-none absolute z-10 whitespace-nowrap px-2 py-1 text-xs leading-tight"
      style={{
        left: flip ? undefined : x + 10,
        right: flip ? width - x + 10 : undefined,
        top: Math.max(0, y - 14),
      }}
    >
      {children}
    </div>
  );
}

/* ================================================================= bar series */

/**
 * Vertical bars over a time axis. A zero day still draws a baseline tick, because a gap and
 * a zero mean different things and the gap is the one worth seeing.
 */
export function Bars({
  data,
  height = 150,
  format = (value: number) => String(value),
  color = "var(--c-accent)",
  emptyLabel = "Nothing yet",
}: {
  data: Point[];
  height?: number;
  format?: (value: number) => string;
  color?: string;
  emptyLabel?: string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const redraw = useRedraw(signatureOf(data), hasValue(data));

  const max = Math.max(1, ...data.map((point) => point.value));
  const axis = 16;
  const plot = height - axis;
  const slot = data.length ? width / data.length : 0;

  return (
    <div ref={ref} className="relative w-full select-none" style={{ height }}>
      {width > 0 && data.length > 0 ? (
        <>
          <svg
            key={redraw.key}
            width={width}
            height={height}
            role="img"
            onMouseLeave={() => setHover(null)}
          >
            {/* Three gridlines are enough to read a value off; more is noise. */}
            {[0, 0.5, 1].map((fraction) => (
              <line
                key={fraction}
                x1={0}
                x2={width}
                y1={plot - plot * fraction + 0.5}
                y2={plot - plot * fraction + 0.5}
                stroke={fraction === 0 ? "var(--c-line-strong)" : "var(--c-line)"}
                strokeWidth={1}
                strokeDasharray={fraction === 0 ? undefined : "3 3"}
              />
            ))}

            {data.map((point, index) => {
              const barWidth = Math.max(3, Math.min(26, slot - 5));
              const x = index * slot + (slot - barWidth) / 2;
              const barHeight = point.value > 0 ? Math.max(2, (point.value / max) * (plot - 8)) : 0;
              const active = hover === index;
              return (
                <g key={`${point.label}-${index}`}>
                  {/* A full-height hit area: aiming at a 4px bar is not a fair ask. */}
                  <rect
                    x={index * slot}
                    y={0}
                    width={slot}
                    height={plot}
                    fill="transparent"
                    onMouseEnter={() => setHover(index)}
                  />
                  {active && (
                    <rect x={index * slot} y={0} width={slot} height={plot} fill="var(--c-sunken)" />
                  )}
                  {barHeight > 0 ? (
                    <rect
                      className={redraw.animate ? "grow-y" : undefined}
                      style={redraw.animate ? { animationDelay: `${Math.min(index * 18, 300)}ms` } : undefined}
                      x={x}
                      y={plot - barHeight}
                      width={barWidth}
                      height={barHeight}
                      rx={2.5}
                      fill={color}
                      opacity={hover === null || active ? 1 : 0.45}
                    />
                  ) : (
                    <rect
                      x={x}
                      y={plot - 1.5}
                      width={barWidth}
                      height={1.5}
                      fill="var(--c-line-strong)"
                    />
                  )}
                  {(data.length <= 12 || index % Math.ceil(data.length / 12) === 0) && (
                    <text
                      x={index * slot + slot / 2}
                      y={height - 4}
                      textAnchor="middle"
                      className="text-2xs"
                      fill={active ? "var(--c-ink)" : "var(--c-faint)"}
                    >
                      {point.label}
                    </text>
                  )}
                </g>
              );
            })}
          </svg>

          {hover !== null && data[hover] && (
            <Tip x={hover * slot + slot / 2} y={0} width={width}>
              <span className="font-semibold text-ink">{format(data[hover].value)}</span>
              <span className="ml-1.5 text-muted">{data[hover].hint ?? data[hover].label}</span>
            </Tip>
          )}
        </>
      ) : (
        <div className="flex h-full items-center justify-center text-sm text-faint">
          {emptyLabel}
        </div>
      )}
    </div>
  );
}

/* ================================================================== area line */

/**
 * A trend over time. Monotone-cubic smoothing, so the curve never invents a peak between
 * two points the way a naive spline does.
 */
export function AreaLine({
  data,
  height = 150,
  format = (value: number) => String(value),
  color = "var(--c-accent)",
  fill = "var(--c-accent-soft)",
  emptyLabel = "Nothing in this window",
}: {
  data: Point[];
  height?: number;
  format?: (value: number) => string;
  color?: string;
  fill?: string;
  /** Said over the axis when every point is zero — a flat line reads as a broken chart. */
  emptyLabel?: string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const redraw = useRedraw(signatureOf(data), data.length > 1 && hasValue(data));

  const axis = 16;
  const plot = height - axis;
  const max = Math.max(1, ...data.map((point) => point.value));
  const step = data.length > 1 ? width / (data.length - 1) : width;

  const points = data.map((point, index) => {
    const x = data.length > 1 ? index * step : width / 2;
    const y = plot - (point.value / max) * (plot - 8) - 2;
    return [x, y] as const;
  });

  const path = smooth(points);
  const area = points.length
    ? `${path} L${points[points.length - 1][0]},${plot} L${points[0][0]},${plot} Z`
    : "";

  return (
    <div ref={ref} className="relative w-full select-none" style={{ height }}>
      {!hasValue(data) && (
        <p className="absolute inset-0 z-[1] flex items-center justify-center text-sm text-muted">{emptyLabel}</p>
      )}
      {width > 0 && points.length > 1 && (
        <>
          <svg key={redraw.key} width={width} height={height} role="img" onMouseLeave={() => setHover(null)}>
            {[0, 0.5, 1].map((fraction) => (
              <line
                key={fraction}
                x1={0}
                x2={width}
                y1={plot - plot * fraction + 0.5}
                y2={plot - plot * fraction + 0.5}
                stroke={fraction === 0 ? "var(--c-line-strong)" : "var(--c-line)"}
                strokeWidth={1}
                strokeDasharray={fraction === 0 ? undefined : "3 3"}
              />
            ))}

            <path d={area} fill={fill} />
            <path
              d={path}
              fill="none"
              stroke={color}
              strokeWidth={1.8}
              strokeLinecap="round"
              strokeLinejoin="round"
              {...(redraw.animate ? WRITE_ON : {})}
            />

            {hover !== null && points[hover] && (
              <>
                <line
                  x1={points[hover][0]}
                  x2={points[hover][0]}
                  y1={0}
                  y2={plot}
                  stroke="var(--c-line-strong)"
                  strokeWidth={1}
                />
                <circle
                  cx={points[hover][0]}
                  cy={points[hover][1]}
                  r={3.5}
                  fill="var(--c-surface)"
                  stroke={color}
                  strokeWidth={2}
                />
              </>
            )}

            {data.map((_point, index) => (
              <rect
                key={index}
                x={index * step - step / 2}
                y={0}
                width={step}
                height={plot}
                fill="transparent"
                onMouseEnter={() => setHover(index)}
              />
            ))}

            {data.map((point, index) =>
              data.length <= 12 || index % Math.ceil(data.length / 12) === 0 ? (
                <text
                  key={`l${index}`}
                  x={index * step}
                  y={height - 4}
                  // The first point sits at x=0 and the last at x=width, so a centred label
                  // spills half of itself outside the svg and is clipped — `13` read as `3`
                  // and `28` as `8` on every chart drawn this way. Anchor to the edge there.
                  textAnchor={index === 0 ? "start" : index === data.length - 1 ? "end" : "middle"}
                  className="text-2xs"
                  fill="var(--c-faint)"
                >
                  {point.label}
                </text>
              ) : null,
            )}
          </svg>

          {hover !== null && data[hover] && (
            <Tip x={points[hover][0]} y={points[hover][1]} width={width}>
              <span className="font-semibold text-ink">{format(data[hover].value)}</span>
              <span className="ml-1.5 text-muted">{data[hover].hint ?? data[hover].label}</span>
            </Tip>
          )}
        </>
      )}
    </div>
  );
}

/**
 * Monotone cubic: a smooth curve through every point that never overshoots the data.
 *
 * Steffen's method, the one d3's `curveMonotoneX` uses. The tangent at each point is the smaller
 * of its two neighbouring slopes (zero where the data turns), so a steady rise is drawn as a rise
 * and a peak is never invented between two points.
 *
 * This used to put a *horizontal* tangent at every point — control points at the same height as
 * the point they leave — which does not overshoot, but flattens the line at every sample: thirty
 * days of a steadily climbing total drew as thirty little steps of waves, and the comment above
 * it said monotone cubic.
 */
function smooth(points: readonly (readonly [number, number])[]): string {
  const n = points.length;
  if (n < 2) return "";
  if (n === 2) return `M${points[0][0]},${points[0][1]} L${points[1][0]},${points[1][1]}`;
  const sign = (value: number) => (value < 0 ? -1 : value > 0 ? 1 : 0);
  // The secant slope of each segment.
  const slope: number[] = [];
  for (let i = 0; i < n - 1; i++) {
    const h = points[i + 1][0] - points[i][0];
    slope.push(h ? (points[i + 1][1] - points[i][1]) / h : 0);
  }
  // The tangent at each interior point (Steffen), then the two ends from their one neighbour.
  const tangent = new Array<number>(n).fill(0);
  for (let i = 1; i < n - 1; i++) {
    const h0 = points[i][0] - points[i - 1][0];
    const h1 = points[i + 1][0] - points[i][0];
    const s0 = slope[i - 1];
    const s1 = slope[i];
    const p = h0 + h1 ? (s0 * h1 + s1 * h0) / (h0 + h1) : 0;
    tangent[i] = (sign(s0) + sign(s1)) * Math.min(Math.abs(s0), Math.abs(s1), 0.5 * Math.abs(p)) || 0;
  }
  tangent[0] = (3 * slope[0] - tangent[1]) / 2;
  tangent[n - 1] = (3 * slope[n - 2] - tangent[n - 2]) / 2;
  const path = [`M${points[0][0]},${points[0][1]}`];
  for (let i = 0; i < n - 1; i++) {
    const [x0, y0] = points[i];
    const [x1, y1] = points[i + 1];
    const third = (x1 - x0) / 3;
    path.push(
      `C${x0 + third},${y0 + tangent[i] * third} ${x1 - third},${y1 - tangent[i + 1] * third} ${x1},${y1}`,
    );
  }
  return path.join(" ");
}

/* ================================================================== horizontal */

/** Ranked categories — read left to right, which is how a "top ten" is actually scanned. */
export function HBars({
  data,
  format = (value: number) => String(value),
  max: givenMax,
  colorFor,
  leading,
  labelWidth = 72,
  onBar,
}: {
  data: Point[];
  format?: (value: number) => string;
  max?: number;
  colorFor?: (point: Point, index: number) => string;
  leading?: (point: Point) => ReactNode;
  labelWidth?: number;
  /** Open the thing the bar is about. `Donut` has had `onSlice` since it was written, and a
   *  ranked list is the chart most likely to be answering *which one next* — the dashboard's
   *  country ranking named the country worth running and then left the operator to find it
   *  themselves in a list of everything (§198). Omit it and the row is inert, as before. */
  onBar?: (point: Point, index: number) => void;
}) {
  const max = Math.max(1, givenMax ?? Math.max(...data.map((point) => point.value), 0));
  const redraw = useRedraw(signatureOf(data), hasValue(data));
  return (
    <div key={redraw.key} className="space-y-1">
      {data.map((point, index) => (
        <Row
          key={point.label}
          onBar={onBar ? () => onBar(point, index) : undefined}
          title={point.hint ?? `${point.label}: ${format(point.value)}`}
        >
          {/* A flex row, so a leading flag is separated from the label.
              Both used to sit inline in one `truncate` span with nothing between them, and
              JSX puts no space between adjacent expressions — so the flag's right edge met
              the first letter, and its `ring-1` (a shadow, which takes no layout) painted
              over it. The country chart read "🇵🇱PL" with the P under the flag. */}
          <span
            className="flex shrink-0 items-center gap-1.5 text-sm text-muted"
            style={{ width: labelWidth }}
          >
            {leading?.(point)}
            <span className="min-w-0 truncate">{point.label}</span>
          </span>
          <div className="h-[13px] min-w-0 flex-1 overflow-hidden rounded-sm bg-sunken">
            <div
              className={cx(redraw.animate && "grow-x", "h-full rounded-sm transition-opacity group-hover:opacity-80")}
              style={{
                /* No bar where there is no value. The 2% floor exists so a small positive
                   figure still shows as a sliver; it used to apply to zero as well, so a
                   country with *no buyer* drew the same sliver as one paying a cent. */
                width: point.value > 0 ? `${Math.max(2, (point.value / max) * 100)}%` : "0%",
                background: colorFor?.(point, index) ?? SERIES[index % SERIES.length],
                animationDelay: redraw.animate ? `${Math.min(index * 40, 320)}ms` : undefined,
              }}
            />
          </div>
          <span
            className={cx(
              "w-[58px] shrink-0 text-right text-sm tabular-nums",
              point.display ? "text-faint" : "text-ink",
            )}
          >
            {point.display ?? format(point.value)}
          </span>
        </Row>
      ))}
      {data.length === 0 && (
        <p className="py-5 text-center text-sm text-faint">Nothing to rank yet</p>
      )}
    </div>
  );
}

/** One bar: a plain row, or a button when there is somewhere to go. A `<div onClick>` would
 *  have looked the same and been unreachable from the keyboard. */
function Row({
  onBar,
  title,
  children,
}: {
  onBar?: () => void;
  title: string;
  children: ReactNode;
}) {
  const shared = "group flex w-full items-center gap-2 text-left";
  return onBar ? (
    <Tooltip tip={title}>
      <button type="button" onClick={onBar} className={cx(shared, "press rounded-sm")}>
        {children}
      </button>
    </Tooltip>
  ) : (
    <Tooltip tip={title}>
      <div className={shared}>
        {children}
      </div>
    </Tooltip>
  );
}

/* ======================================================================= donut */

/** Composition of a whole. Used only where the parts genuinely sum to something — a donut
 *  of unrelated numbers is a lie with a hole in it. */
export function Donut({
  data,
  size = 132,
  thickness = 15,
  centerLabel,
  centerValue,
  colorFor,
  onSlice,
}: {
  data: Point[];
  size?: number;
  thickness?: number;
  centerLabel?: string;
  centerValue?: ReactNode;
  colorFor?: (point: Point, index: number) => string;
  onSlice?: (point: Point) => void;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const total = data.reduce((sum, point) => sum + point.value, 0);
  const radius = (size - thickness) / 2;
  const circumference = 2 * Math.PI * radius;

  let offset = 0;
  const slices = data.map((point, index) => {
    const fraction = total > 0 ? point.value / total : 0;
    const dash = fraction * circumference;
    const entry = { point, index, dash, offset };
    offset += dash;
    return entry;
  });

  return (
    <div className="flex items-center gap-4">
      <div className="relative shrink-0" style={{ width: size, height: size }}>
        <svg width={size} height={size} role="img">
          <g transform={`translate(${size / 2} ${size / 2}) rotate(-90)`}>
            <circle r={radius} fill="none" stroke="var(--c-sunken)" strokeWidth={thickness} />
            {total > 0 &&
              slices.map(({ point, index, dash, offset: start }) => (
                <circle
                  key={point.label}
                  r={radius}
                  fill="none"
                  stroke={colorFor?.(point, index) ?? SERIES[index % SERIES.length]}
                  strokeWidth={hover === index ? thickness + 4 : thickness}
                  strokeDasharray={`${dash} ${circumference - dash}`}
                  strokeDashoffset={-start}
                  opacity={hover === null || hover === index ? 1 : 0.4}
                  className="cursor-pointer transition-all duration-150"
                  onMouseEnter={() => setHover(index)}
                  onMouseLeave={() => setHover(null)}
                  onClick={() => onSlice?.(point)}
                />
              ))}
          </g>
        </svg>
        <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
          <span className="font-mono text-xl font-medium leading-none tabular-nums text-ink">
            {hover !== null ? data[hover].value : centerValue}
          </span>
          <span className="mt-0.5 max-w-[80px] truncate text-2xs capitalize text-faint">
            {hover !== null ? data[hover].label.replace(/_/g, " ") : centerLabel}
          </span>
        </div>
      </div>

      <ul className="min-w-0 flex-1 space-y-[3px]">
        {data.map((point, index) => (
          <li key={point.label}>
            {/* A button when it opens something, so the keyboard reaches it too. */}
            <button
              type="button"
              disabled={!onSlice}
              onMouseEnter={() => setHover(index)}
              onMouseLeave={() => setHover(null)}
              onFocus={() => setHover(index)}
              onBlur={() => setHover(null)}
              onClick={() => onSlice?.(point)}
              className={cx(
                "flex w-full items-center gap-1.5 rounded-sm px-1 py-px text-left text-sm disabled:cursor-default",
                onSlice && "cursor-pointer",
                hover === index && "bg-sunken",
              )}
            >
            <span
              className="h-2 w-2 shrink-0 rounded-sm"
              style={{ background: colorFor?.(point, index) ?? SERIES[index % SERIES.length] }}
            />
            <span className="min-w-0 flex-1 truncate capitalize text-muted">
              {point.label.replace(/_/g, " ")}
            </span>
            <span className="shrink-0 font-medium tabular-nums text-ink">{point.value}</span>
            <span className="w-8 shrink-0 text-right tabular-nums text-faint">
              {total > 0 ? `${Math.round((point.value / total) * 100)}%` : "—"}
            </span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

/* ================================================================== sparkline */

/** A trend inside a stat tile. No axes: the number beside it carries the magnitude, this
 *  only has to carry the shape. */
export function Sparkline({
  values,
  height = 26,
  color = "var(--c-accent)",
  fill = "var(--c-accent-soft)",
  baseline = "zero",
}: {
  values: number[];
  height?: number;
  color?: string;
  fill?: string;
  /**
   * What the bottom of the box means.
   *
   * `zero` — the floor is nothing, so the height of the line is the size of the quantity.
   * Right for money: a day that earned nothing should read as nothing.
   *
   * `range` — the floor is the series' own low, so the shape of the line is the shape of
   * the change. Right for a price, which never goes to zero: against a zero floor thirty
   * flat closes at $1.70 drew the line hard against the ceiling and filled everything under
   * it, so eleven of seventeen countries in the Prices matrix showed an identical solid
   * slab in a column headed *Trend*. A block is not a trend; it is the absence of one, and
   * that case is now drawn as what it is — one flat line, no fill.
   */
  baseline?: "zero" | "range";
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const redraw = useRedraw(values.join("|"), values.length > 1 && values.some((value) => value !== 0));
  const low = Math.min(...values);
  const high = Math.max(...values);
  const flat = baseline === "range" && high === low;
  const max = baseline === "range" ? high : Math.max(1, ...values);
  const min = baseline === "range" ? low : Math.min(0, ...values);
  const span = max - min || 1;

  const points = values.map((value, index) => {
    const x = values.length === 1 ? width : (index / (values.length - 1)) * width;
    const y = flat ? height / 2 : height - ((value - min) / span) * (height - 3) - 1.5;
    return [x, y] as const;
  });

  const line = smooth(points);
  const area =
    points.length && !flat
      ? `${line} L${points[points.length - 1][0]},${height} L${points[0][0]},${height} Z`
      : "";

  return (
    <div ref={ref} className="w-full" style={{ height }}>
      {width > 0 && points.length > 1 && (
        <svg key={redraw.key} width={width} height={height} aria-hidden="true">
          {area && <path d={area} fill={fill} />}
          <path
            d={line}
            fill="none"
            stroke={color}
            strokeWidth={1.5}
            strokeLinejoin="round"
            strokeLinecap="round"
            {...(redraw.animate ? WRITE_ON : {})}
          />
        </svg>
      )}
    </div>
  );
}

/* ==================================================================== heat bar */

/** A price against the best available, shaded by how close it is. Makes the spread between
 *  buyers visible at a glance, which is the whole argument for routing. */
export function PriceHeat({
  value,
  best,
  children,
}: {
  value: number | null;
  best: number | null;
  children: ReactNode;
}) {
  if (value === null || best === null || best <= 0) {
    return <span className="text-faint">{children}</span>;
  }
  const ratio = value / best;
  return (
    <span
      className={cx(
        "inline-block rounded px-1.5 py-0.5 tabular-nums",
        ratio >= 0.999
          ? "bg-good-soft font-semibold text-good"
          : ratio >= 0.85
            ? "text-ink"
            : "text-muted",
      )}
    >
      {children}
    </span>
  );
}

/** A compact stacked bar — proportions in one line, for a panel footer or a tile. */
export function MiniStack({
  parts,
  height = 6,
}: {
  parts: { label: string; value: number; color?: string }[];
  height?: number;
}) {
  const total = parts.reduce((sum, part) => sum + part.value, 0) || 1;
  const redraw = useRedraw(signatureOf(parts), hasValue(parts));
  return (
    <div
      key={redraw.key}
      className="flex w-full overflow-hidden rounded-control bg-sunken"
      style={{ height }}
      role="img"
      aria-label={parts.map((part) => `${part.label} ${part.value}`).join(", ")}
    >
      {parts.map((part, index) => (
        <Tooltip tip={`${part.label}: ${part.value}`} key={part.label}>
          <div
            className={redraw.animate ? "grow-x h-full" : "h-full"}
            style={{
              width: `${(part.value / total) * 100}%`,
              background: part.color ?? SERIES[index % SERIES.length],
              animationDelay: redraw.animate ? `${index * 60}ms` : undefined,
            }}
          />
        </Tooltip>
      ))}
    </div>
  );
}

export { money };
