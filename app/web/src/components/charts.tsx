/**
 * Charts, drawn by hand in SVG.
 *
 * No charting library. Four shapes cover everything this app has to show, none of them
 * needs animation, interaction beyond a tooltip, or a 200 KB dependency — and every one of
 * them inherits the theme through `currentColor` and the palette variables, which a
 * canvas-based library would not.
 *
 * They measure their container rather than guessing, so a panel that is 380px wide on a
 * laptop and 900px on the operator's monitor draws correctly in both.
 */

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

import { cx } from "./ui";

/** Width of the element, tracked. Height is always given by the caller — charts that pick
 *  their own height make rows of panels ragged. */
function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);

  useLayoutEffect(() => {
    const element = ref.current;
    if (!element) return;
    setWidth(element.clientWidth);
    const observer = new ResizeObserver((entries) => {
      const next = entries[0]?.contentRect.width ?? 0;
      setWidth((current) => (Math.abs(current - next) > 0.5 ? next : current));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  return [ref, width] as const;
}

const PALETTE = [
  "var(--c-accent)",
  "var(--c-good)",
  "var(--c-warn)",
  "var(--c-info)",
  "var(--c-bad)",
  "var(--c-neutral)",
];

export type Point = { label: string; value: number; hint?: string };

/* ================================================================= bar series */

/**
 * Vertical bars over a time axis. Zero-valued days still draw a baseline tick, because a
 * gap and a zero mean different things and the gap is the one worth seeing.
 */
export function Bars({
  data,
  height = 180,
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
  const max = Math.max(1, ...data.map((point) => point.value));
  const padBottom = 18;
  const plot = height - padBottom;

  return (
    <div ref={ref} className="w-full">
      {width > 0 && data.length > 0 ? (
        <svg width={width} height={height} role="img">
          {/* Three gridlines are enough to read a value off; more is noise. */}
          {[0.5, 1].map((fraction) => (
            <line
              key={fraction}
              x1={0}
              x2={width}
              y1={plot - plot * fraction}
              y2={plot - plot * fraction}
              stroke="var(--c-line)"
              strokeWidth={1}
            />
          ))}
          <line x1={0} x2={width} y1={plot} y2={plot} stroke="var(--c-line-strong)" strokeWidth={1} />

          {data.map((point, index) => {
            const slot = width / data.length;
            const barWidth = Math.max(3, Math.min(28, slot - 6));
            const x = index * slot + (slot - barWidth) / 2;
            const barHeight = point.value > 0 ? Math.max(2, (point.value / max) * (plot - 6)) : 0;
            return (
              <g key={`${point.label}-${index}`}>
                <title>{point.hint ?? `${point.label}: ${format(point.value)}`}</title>
                {barHeight > 0 ? (
                  <rect
                    x={x}
                    y={plot - barHeight}
                    width={barWidth}
                    height={barHeight}
                    rx={2}
                    fill={color}
                  />
                ) : (
                  <rect x={x} y={plot - 1.5} width={barWidth} height={1.5} fill="var(--c-line-strong)" />
                )}
                {/* Label every bar when they fit, otherwise every other one. */}
                {(data.length <= 10 || index % 2 === 0) && (
                  <text
                    x={x + barWidth / 2}
                    y={height - 5}
                    textAnchor="middle"
                    fontSize={10}
                    fill="var(--c-faint)"
                  >
                    {point.label}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
      ) : (
        <div className="flex items-center justify-center text-[12px] text-faint" style={{ height }}>
          {emptyLabel}
        </div>
      )}
    </div>
  );
}

/* ================================================================== horizontal */

/** Ranked categories. Reads left to right, which is how a "top ten" is actually scanned. */
export function HBars({
  data,
  format = (value: number) => String(value),
  max: givenMax,
  colorFor,
  leading,
}: {
  data: Point[];
  format?: (value: number) => string;
  max?: number;
  colorFor?: (point: Point, index: number) => string;
  /** Something to draw before the label — a flag, usually. */
  leading?: (point: Point) => ReactNode;
}) {
  const max = Math.max(1, givenMax ?? Math.max(...data.map((point) => point.value), 0));
  return (
    <div className="space-y-1.5">
      {data.map((point, index) => (
        <div key={point.label} className="flex items-center gap-2" title={point.hint}>
          <span className="w-[74px] shrink-0 truncate text-[12px] text-muted">
            {leading?.(point)}
            {point.label}
          </span>
          <div className="h-[14px] min-w-0 flex-1 overflow-hidden rounded-[3px] bg-sunken">
            <div
              className="h-full rounded-[3px]"
              style={{
                width: `${Math.max(2, (point.value / max) * 100)}%`,
                background: colorFor?.(point, index) ?? PALETTE[index % PALETTE.length],
              }}
            />
          </div>
          <span className="w-[62px] shrink-0 text-right text-[12px] tabular-nums text-ink">
            {format(point.value)}
          </span>
        </div>
      ))}
      {data.length === 0 && (
        <p className="py-6 text-center text-[12px] text-faint">Nothing to rank yet</p>
      )}
    </div>
  );
}

/* ======================================================================= donut */

/** Composition of a whole. Only ever used where the parts genuinely sum to something —
 *  a donut of unrelated numbers is a lie with a hole in it. */
export function Donut({
  data,
  size = 150,
  thickness = 18,
  centerLabel,
  centerValue,
  colorFor,
}: {
  data: Point[];
  size?: number;
  thickness?: number;
  centerLabel?: string;
  centerValue?: ReactNode;
  colorFor?: (point: Point, index: number) => string;
}) {
  const total = data.reduce((sum, point) => sum + point.value, 0);
  const radius = (size - thickness) / 2;
  const circumference = 2 * Math.PI * radius;

  let offset = 0;

  return (
    <div className="flex items-center gap-5">
      <svg width={size} height={size} className="shrink-0" role="img">
        <g transform={`translate(${size / 2} ${size / 2}) rotate(-90)`}>
          <circle r={radius} fill="none" stroke="var(--c-sunken)" strokeWidth={thickness} />
          {total > 0 &&
            data.map((point, index) => {
              const fraction = point.value / total;
              const dash = fraction * circumference;
              const element = (
                <circle
                  key={point.label}
                  r={radius}
                  fill="none"
                  stroke={colorFor?.(point, index) ?? PALETTE[index % PALETTE.length]}
                  strokeWidth={thickness}
                  strokeDasharray={`${dash} ${circumference - dash}`}
                  strokeDashoffset={-offset}
                >
                  <title>
                    {point.label}: {point.value} ({Math.round(fraction * 100)}%)
                  </title>
                </circle>
              );
              offset += dash;
              return element;
            })}
        </g>
        {(centerValue !== undefined || centerLabel) && (
          <g>
            <text
              x={size / 2}
              y={size / 2 - 2}
              textAnchor="middle"
              fontSize={22}
              fontWeight={600}
              fill="var(--c-ink)"
            >
              {centerValue}
            </text>
            <text
              x={size / 2}
              y={size / 2 + 14}
              textAnchor="middle"
              fontSize={10}
              fill="var(--c-faint)"
            >
              {centerLabel}
            </text>
          </g>
        )}
      </svg>

      <ul className="min-w-0 flex-1 space-y-1.5">
        {data.map((point, index) => (
          <li key={point.label} className="flex items-center gap-2 text-[12px]">
            <span
              className="h-2.5 w-2.5 shrink-0 rounded-[2px]"
              style={{ background: colorFor?.(point, index) ?? PALETTE[index % PALETTE.length] }}
            />
            <span className="min-w-0 flex-1 truncate capitalize text-muted">
              {point.label.replace(/_/g, " ")}
            </span>
            <span className="shrink-0 tabular-nums font-medium text-ink">{point.value}</span>
            <span className="w-9 shrink-0 text-right tabular-nums text-faint">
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
  height = 30,
  color = "var(--c-accent)",
}: {
  values: number[];
  height?: number;
  color?: string;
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

  const line = points.map(([x, y], index) => `${index === 0 ? "M" : "L"}${x},${y}`).join(" ");
  const area = points.length
    ? `${line} L${points[points.length - 1][0]},${height} L${points[0][0]},${height} Z`
    : "";

  const gradientId = useRef(`spark-${Math.floor(performance.now() * 1000) % 1e9}`).current;

  return (
    <div ref={ref} className="w-full" style={{ height }}>
      {width > 0 && points.length > 1 && (
        <svg width={width} height={height} aria-hidden="true">
          <defs>
            <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={color} stopOpacity={0.28} />
              <stop offset="100%" stopColor={color} stopOpacity={0} />
            </linearGradient>
          </defs>
          <path d={area} fill={`url(#${gradientId})`} />
          <path d={line} fill="none" stroke={color} strokeWidth={1.6} strokeLinejoin="round" />
        </svg>
      )}
    </div>
  );
}

/* ==================================================================== heat row */

/** One country, one cell per buyer, shaded by how good that buyer's price is. Makes the
 *  spread between buyers visible at a glance — which is the whole argument for routing. */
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
  const className =
    ratio >= 0.999
      ? "bg-good-soft text-good font-semibold"
      : ratio >= 0.85
        ? "text-ink"
        : "text-muted";
  return (
    <span className={cx("inline-block rounded px-1.5 py-0.5 tabular-nums", className)}>
      {children}
    </span>
  );
}

/** Re-render on an interval so relative times stay honest without a query refetch. */
export function useTicker(ms = 30_000) {
  const [, setTick] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setTick((value) => value + 1), ms);
    return () => clearInterval(timer);
  }, [ms]);
}
