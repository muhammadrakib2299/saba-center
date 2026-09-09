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
 * * **They draw themselves in.** Bars grow from the axis, lines write on. 400ms, once, and
 *   it stops — motion that says "this is current data", not motion for its own sake.
 * * **Hover is a real reading.** A crosshair and a value box, because "roughly 60" is not
 *   what anyone came to the screen for.
 * * **Flat fills only.** No gradients anywhere, per the house rule; an area chart uses a
 *   solid tint token instead of fading one.
 * * **They measure their container**, so a panel that is 380px on a laptop and 900px on the
 *   operator's monitor is drawn correctly in both.
 */

import type { ReactNode } from "react";
import { useState } from "react";

import { cx, money, useWidth } from "./ui";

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

/* ==================================================================== tooltip */

export function Tip({ x, y, width, children }: { x: number; y: number; width: number; children: ReactNode }) {
  // Keep the box inside the plot: at the right-hand edge it flips to the other side.
  const flip = x > width - 110;
  return (
    <div
      className="pop pointer-events-none absolute z-10 whitespace-nowrap px-2 py-1 text-[11px] leading-tight"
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

  const max = Math.max(1, ...data.map((point) => point.value));
  const axis = 16;
  const plot = height - axis;
  const slot = data.length ? width / data.length : 0;

  return (
    <div ref={ref} className="relative w-full select-none" style={{ height }}>
      {width > 0 && data.length > 0 ? (
        <>
          <svg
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
                      className="grow-y"
                      style={{ animationDelay: `${Math.min(index * 18, 300)}ms` }}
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
                      fontSize={9.5}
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
        <div className="flex h-full items-center justify-center text-[11.5px] text-faint">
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
}: {
  data: Point[];
  height?: number;
  format?: (value: number) => string;
  color?: string;
  fill?: string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);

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
      {width > 0 && points.length > 1 && (
        <>
          <svg width={width} height={height} role="img" onMouseLeave={() => setHover(null)}>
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
              className="draw"
              d={path}
              fill="none"
              stroke={color}
              strokeWidth={1.8}
              strokeLinecap="round"
              strokeLinejoin="round"
              pathLength={1}
              strokeDasharray={1}
              strokeDashoffset={1}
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
                  fontSize={9.5}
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

/** Monotone cubic: a smooth curve that never overshoots the data it passes through. */
function smooth(points: readonly (readonly [number, number])[]): string {
  if (points.length < 2) return "";
  const path = [`M${points[0][0]},${points[0][1]}`];
  for (let index = 0; index < points.length - 1; index++) {
    const [x0, y0] = points[index];
    const [x1, y1] = points[index + 1];
    const dx = (x1 - x0) * 0.4;
    path.push(`C${x0 + dx},${y0} ${x1 - dx},${y1} ${x1},${y1}`);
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
  return (
    <div className="space-y-1">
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
            className="flex shrink-0 items-center gap-1.5 text-[11.5px] text-muted"
            style={{ width: labelWidth }}
          >
            {leading?.(point)}
            <span className="min-w-0 truncate">{point.label}</span>
          </span>
          <div className="h-[13px] min-w-0 flex-1 overflow-hidden rounded-[3px] bg-sunken">
            <div
              className="grow-x h-full rounded-[3px] transition-opacity group-hover:opacity-80"
              style={{
                width: `${Math.max(2, (point.value / max) * 100)}%`,
                background: colorFor?.(point, index) ?? SERIES[index % SERIES.length],
                animationDelay: `${Math.min(index * 40, 320)}ms`,
              }}
            />
          </div>
          <span
            className={cx(
              "w-[58px] shrink-0 text-right text-[11.5px] tabular-nums",
              point.display ? "text-faint" : "text-ink",
            )}
          >
            {point.display ?? format(point.value)}
          </span>
        </Row>
      ))}
      {data.length === 0 && (
        <p className="py-5 text-center text-[11.5px] text-faint">Nothing to rank yet</p>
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
    <button type="button" onClick={onBar} title={title} className={cx(shared, "press rounded-[3px]")}>
      {children}
    </button>
  ) : (
    <div className={shared} title={title}>
      {children}
    </div>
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
          <span className="font-mono text-[20px] font-medium leading-none tabular-nums text-ink">
            {hover !== null ? data[hover].value : centerValue}
          </span>
          <span className="mt-0.5 max-w-[80px] truncate text-[9.5px] capitalize text-faint">
            {hover !== null ? data[hover].label.replace(/_/g, " ") : centerLabel}
          </span>
        </div>
      </div>

      <ul className="min-w-0 flex-1 space-y-[3px]">
        {data.map((point, index) => (
          <li
            key={point.label}
            onMouseEnter={() => setHover(index)}
            onMouseLeave={() => setHover(null)}
            onClick={() => onSlice?.(point)}
            className={cx(
              "flex items-center gap-1.5 rounded px-1 py-[1px] text-[11.5px]",
              onSlice && "cursor-pointer",
              hover === index && "bg-sunken",
            )}
          >
            <span
              className="h-2 w-2 shrink-0 rounded-[2px]"
              style={{ background: colorFor?.(point, index) ?? SERIES[index % SERIES.length] }}
            />
            <span className="min-w-0 flex-1 truncate capitalize text-muted">
              {point.label.replace(/_/g, " ")}
            </span>
            <span className="shrink-0 font-medium tabular-nums text-ink">{point.value}</span>
            <span className="w-8 shrink-0 text-right tabular-nums text-faint">
              {total > 0 ? `${Math.round((point.value / total) * 100)}%` : "—"}
            </span>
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
        <svg width={width} height={height} aria-hidden="true">
          {area && <path d={area} fill={fill} />}
          <path
            className="draw"
            d={line}
            fill="none"
            stroke={color}
            strokeWidth={1.5}
            strokeLinejoin="round"
            strokeLinecap="round"
            pathLength={1}
            strokeDasharray={1}
            strokeDashoffset={1}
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
  return (
    <div
      className="flex w-full overflow-hidden rounded-full bg-sunken"
      style={{ height }}
      role="img"
      aria-label={parts.map((part) => `${part.label} ${part.value}`).join(", ")}
    >
      {parts.map((part, index) => (
        <div
          key={part.label}
          className="grow-x h-full"
          title={`${part.label}: ${part.value}`}
          style={{
            width: `${(part.value / total) * 100}%`,
            background: part.color ?? SERIES[index % SERIES.length],
            animationDelay: `${index * 60}ms`,
          }}
        />
      ))}
    </div>
  );
}

export { money };
