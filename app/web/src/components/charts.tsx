/**
 * Charts, drawn by hand in SVG.
 *
 * No charting library: five shapes cover everything this app shows, and every one of them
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
  hint?: string;
  /** What to print instead of `format(value)`.
   *
   * A bar is a quantity, but the number beside it is a *claim*. Where a zero means "not
   * known" rather than "nothing" — a buyer that confirms sales without ever naming an
   * amount — printing `$0.00` states something false, and this is how the caller says so. */
  display?: string;
};

/* ==================================================================== tooltip */

function Tip({ x, y, width, children }: { x: number; y: number; width: number; children: ReactNode }) {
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
}: {
  data: Point[];
  format?: (value: number) => string;
  max?: number;
  colorFor?: (point: Point, index: number) => string;
  leading?: (point: Point) => ReactNode;
  labelWidth?: number;
}) {
  const max = Math.max(1, givenMax ?? Math.max(...data.map((point) => point.value), 0));
  return (
    <div className="space-y-1">
      {data.map((point, index) => (
        <div
          key={point.label}
          className="group flex items-center gap-2"
          title={point.hint ?? `${point.label}: ${format(point.value)}`}
        >
          <span
            className="shrink-0 truncate text-[11.5px] text-muted"
            style={{ width: labelWidth }}
          >
            {leading?.(point)}
            {point.label}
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
        </div>
      ))}
      {data.length === 0 && (
        <p className="py-5 text-center text-[11.5px] text-faint">Nothing to rank yet</p>
      )}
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
}: {
  values: number[];
  height?: number;
  color?: string;
  fill?: string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const max = Math.max(1, ...values);
  const min = Math.min(0, ...values);
  const span = max - min || 1;

  const points = values.map((value, index) => {
    const x = values.length === 1 ? width : (index / (values.length - 1)) * width;
    const y = height - ((value - min) / span) * (height - 3) - 1.5;
    return [x, y] as const;
  });

  const line = smooth(points);
  const area = points.length
    ? `${line} L${points[points.length - 1][0]},${height} L${points[0][0]},${height} Z`
    : "";

  return (
    <div ref={ref} className="w-full" style={{ height }}>
      {width > 0 && points.length > 1 && (
        <svg width={width} height={height} aria-hidden="true">
          <path d={area} fill={fill} />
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

/* ================================================================== step lines */

export type LineSeries = {
  key: string;
  label: string;
  /** Epoch milliseconds and integer cents, in time order. A value holds until the next point. */
  points: { t: number; value: number }[];
  color?: string;
};

export type LineDot = {
  t: number;
  value: number;
  label: string;
  hint?: string;
  /** The series this dot belongs to, for its colour; unset draws it in ink. */
  series?: string;
  /** Drawn as a ring rather than a disc — a sale still pending, say. */
  hollow?: boolean;
};

function defaultTimeLabel(t: number): string {
  return new Date(t).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

/**
 * Several series over real time, drawn as **steps**: a price holds until it moves, so the
 * line is flat between moves and vertical at them — a smooth curve here would draw prices
 * that were never offered. One axis, always from zero; a legend whenever there is more than
 * one line; a crosshair that reads every series at the hovered moment; and dots for the
 * moments that are not lines — a sale, at the price actually paid.
 */
export function Lines({
  series,
  dots = [],
  height = 180,
  format = (value: number) => String(value),
  timeLabel = defaultTimeLabel,
  from,
  to,
}: {
  series: LineSeries[];
  dots?: LineDot[];
  height?: number;
  format?: (value: number) => string;
  timeLabel?: (t: number) => string;
  /** Pin the axis to a window, so a series that starts late is drawn where it started. */
  from?: number;
  to?: number;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);

  const axis = 16;
  const pad = 4;
  const plot = height - axis;
  const drawn = series
    .filter((entry) => entry.points.length > 0)
    .map((entry) => ({ ...entry, points: [...entry.points].sort((a, b) => a.t - b.t) }));
  const times = [...drawn.flatMap((entry) => entry.points.map((p) => p.t)), ...dots.map((d) => d.t)];
  const values = [
    ...drawn.flatMap((entry) => entry.points.map((p) => p.value)),
    ...dots.map((d) => d.value),
  ];
  const t0 = from ?? (times.length ? Math.min(...times) : 0);
  const t1 = to ?? (times.length ? Math.max(...times) : 1);
  const span = Math.max(1, t1 - t0);
  const max = Math.max(1, ...values) * 1.08;
  const inner = Math.max(1, width - pad * 2);
  const x = (t: number) => pad + ((t - t0) / span) * inner;
  const y = (value: number) => plot - (value / max) * (plot - 8) - 2;
  const colorOf = (index: number, entry?: LineSeries) => entry?.color ?? SERIES[index % SERIES.length];
  const colorByKey = new Map(drawn.map((entry, index) => [entry.key, colorOf(index, entry)]));

  const stepPath = (entry: LineSeries) => {
    const pts = entry.points;
    let d = `M${x(pts[0].t)},${y(pts[0].value)}`;
    for (let index = 1; index < pts.length; index++) {
      d += ` L${x(pts[index].t)},${y(pts[index - 1].value)} L${x(pts[index].t)},${y(pts[index].value)}`;
    }
    return d;
  };
  const valueAt = (entry: LineSeries, t: number): number | null => {
    let value: number | null = null;
    for (const point of entry.points) {
      if (point.t <= t) value = point.value;
      else break;
    }
    return value;
  };

  const hoverT = hover === null ? null : t0 + ((hover - pad) / inner) * span;
  const nearestDot =
    hover === null
      ? null
      : dots.reduce<{ dot: LineDot; dist: number } | null>((best, dot) => {
          const dist = Math.abs(x(dot.t) - hover);
          return dist <= 8 && (!best || dist < best.dist) ? { dot, dist } : best;
        }, null)?.dot ?? null;

  const tickCount = width > 520 ? 6 : 4;
  const ticks = Array.from({ length: tickCount }, (_, index) => t0 + (span * index) / (tickCount - 1));

  if (!times.length) return null;

  return (
    <div className="w-full select-none">
      {drawn.length > 1 && (
        <div className="mb-1 flex flex-wrap gap-x-3 gap-y-0.5 text-[11px]">
          {drawn.map((entry, index) => (
            <span key={entry.key} className="inline-flex items-center gap-1.5 text-muted">
              <span
                aria-hidden="true"
                className="inline-block h-[3px] w-3 rounded-full"
                style={{ background: colorOf(index, entry) }}
              />
              {entry.label}
              <span className="font-mono tabular-nums text-ink">
                {format(entry.points[entry.points.length - 1].value)}
              </span>
            </span>
          ))}
        </div>
      )}
      <div ref={ref} className="relative w-full" style={{ height }}>
        {width > 0 && (
          <>
            <svg
              width={width}
              height={height}
              role="img"
              onMouseLeave={() => setHover(null)}
              onMouseMove={(event) => setHover(event.nativeEvent.offsetX)}
            >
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

              {drawn.map((entry, index) => (
                <path
                  key={entry.key}
                  className="draw"
                  d={stepPath(entry)}
                  fill="none"
                  stroke={colorOf(index, entry)}
                  strokeWidth={1.8}
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  pathLength={1}
                  strokeDasharray={1}
                  strokeDashoffset={1}
                />
              ))}

              {dots.map((dot, index) => {
                const tone = (dot.series && colorByKey.get(dot.series)) || "var(--c-ink)";
                return (
                  <circle
                    key={index}
                    cx={x(dot.t)}
                    cy={y(dot.value)}
                    r={dot === nearestDot ? 4.5 : 3.5}
                    fill={dot.hollow ? "var(--c-surface)" : tone}
                    stroke={dot.hollow ? tone : "var(--c-surface)"}
                    strokeWidth={dot.hollow ? 1.8 : 1.5}
                  />
                );
              })}

              {hover !== null && hoverT !== null && nearestDot === null && (
                <>
                  <line
                    x1={hover}
                    x2={hover}
                    y1={0}
                    y2={plot}
                    stroke="var(--c-line-strong)"
                    strokeWidth={1}
                  />
                  {drawn.map((entry, index) => {
                    const value = valueAt(entry, hoverT);
                    return value === null ? null : (
                      <circle
                        key={entry.key}
                        cx={hover}
                        cy={y(value)}
                        r={3.5}
                        fill="var(--c-surface)"
                        stroke={colorOf(index, entry)}
                        strokeWidth={2}
                      />
                    );
                  })}
                </>
              )}

              {ticks.map((tick, index) => (
                <text
                  key={index}
                  x={x(tick)}
                  y={height - 4}
                  textAnchor={index === 0 ? "start" : index === ticks.length - 1 ? "end" : "middle"}
                  fontSize={9.5}
                  fill="var(--c-faint)"
                >
                  {timeLabel(tick)}
                </text>
              ))}
            </svg>

            {hover !== null && nearestDot !== null && (
              <Tip x={x(nearestDot.t)} y={y(nearestDot.value)} width={width}>
                <span className="font-semibold text-ink">{nearestDot.label}</span>
                {nearestDot.hint && <span className="ml-1.5 text-muted">{nearestDot.hint}</span>}
              </Tip>
            )}
            {hover !== null && hoverT !== null && nearestDot === null && (
              <Tip x={hover} y={8} width={width}>
                <span className="text-muted">
                  {new Date(hoverT).toLocaleString(undefined, {
                    day: "numeric",
                    month: "short",
                    hour: "2-digit",
                    minute: "2-digit",
                  })}
                </span>
                {drawn.map((entry, index) => {
                  const value = valueAt(entry, hoverT);
                  return (
                    <span key={entry.key} className="block">
                      <span
                        aria-hidden="true"
                        className="mr-1 inline-block h-[3px] w-2.5 rounded-full align-middle"
                        style={{ background: colorOf(index, entry) }}
                      />
                      <span className="text-muted">{entry.label}</span>{" "}
                      <span className="font-semibold text-ink">
                        {value === null ? "—" : format(value)}
                      </span>
                    </span>
                  );
                })}
              </Tip>
            )}
          </>
        )}
      </div>
    </div>
  );
}

export { money };
