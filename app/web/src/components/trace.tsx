/**
 * The monitor: prices drawn the way a ward monitor draws a heart (D64).
 *
 * Two shapes, both alive at the right edge, where *now* is:
 *
 * * **`Pulse`** — one lane per buyer, a flat line that beats once per move: a spike up in
 *   green when the buyer raised a country's price, a spike down in red when it cut one, the
 *   height of the spike the size of the move. A buyer that has not moved all week is a
 *   flatline, which is the true reading. Newest at the right, and the head pulses while the
 *   feed is live.
 * * **`Trace`** — one country, every buyer, as a step through time on an axis that follows
 *   the values rather than starting at zero. `Lines` drew every price from zero, which is
 *   right for revenue and wrong for a price that lives between $0.40 and $0.55: the moves
 *   flattened into one line and the operator read "nothing happened". A move is the whole
 *   point here, so the axis is zoomed to the values and every move is marked, ▲ or ▼, where
 *   it happened.
 *
 * Hand-drawn SVG like the rest of `charts.tsx`, flat fills only, the theme through CSS
 * variables, and a real reading on hover.
 */

import { useState } from "react";

import { SERIES, Tip } from "./charts";
import { cx, useWidth } from "./ui";

export type TracePoint = { t: number; value: number };

export type TraceSeries = {
  key: string;
  label: string;
  /** Epoch milliseconds and integer cents, in time order. A value holds until the next point. */
  points: TracePoint[];
  color?: string;
};

export type TraceDot = {
  t: number;
  value: number;
  label: string;
  hint?: string;
  /** The series this dot belongs to, for its colour; unset draws it in ink. */
  series?: string;
  /** Drawn as a ring rather than a disc — a sale still pending, say. */
  hollow?: boolean;
};

/** One beat of the strip: a buyer moved a country's price. */
export type Beat = {
  lane: string;
  t: number;
  from: number;
  to: number;
  label: string;
  hint?: string;
};

export type Lane = {
  key: string;
  label: string;
  color?: string;
};

/** The tick steps a person would choose, in cents. */
const STEPS = [1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000, 10000, 20000];

/** An axis that follows the values: floor and ceiling padded past them, ticks on a round
 *  step, never below zero — a price is not. */
export function followingScale(values: number[]): { lo: number; hi: number; ticks: number[] } {
  if (!values.length) return { lo: 0, hi: 1, ticks: [0, 1] };
  let min = Math.min(...values);
  let max = Math.max(...values);
  if (min === max) {
    min = min * 0.9;
    max = max * 1.1 || 1;
  }
  const pad = (max - min) * 0.18;
  const step = STEPS.find((s) => (max - min + pad * 2) / s <= 5) ?? STEPS[STEPS.length - 1];
  const lo = Math.max(0, Math.floor((min - pad) / step) * step);
  let hi = Math.ceil((max + pad) / step) * step;
  if (hi <= lo) hi = lo + step;
  const ticks: number[] = [];
  for (let v = lo; v <= hi + 1e-9; v += step) ticks.push(v);
  return { lo, hi, ticks };
}

/** A time label that suits the window: clock time inside two days, the date beyond. */
export function tickLabel(t: number, spanMs: number): string {
  const date = new Date(t);
  if (spanMs <= 48 * 3_600_000) {
    return date.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  }
  return date.toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

function whenLabel(t: number): string {
  return new Date(t).toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** The live head: a dot at *now* on a line, ringed while the feed is live. An HTML overlay
 *  rather than an SVG circle so the bell's `ping-ring` does the ringing. */
function Head({ x, y, color, live }: { x: number; y: number; color: string; live: boolean }) {
  return (
    <span
      aria-hidden="true"
      className={cx("pointer-events-none absolute h-[8px] w-[8px] rounded-full", live && "ping-ring")}
      style={{ left: x - 4, top: y - 4, background: color, color }}
    />
  );
}

/* ====================================================================== pulse */

/**
 * One lane per buyer; one beat per move. The strip reads left to right through the window
 * and ends at *now*, so what a buyer did in the last hour is at the operator's right hand.
 */
export function Pulse({
  lanes,
  beats,
  from,
  to,
  live = false,
  laneHeight = 30,
  format = (value: number) => String(value),
}: {
  lanes: Lane[];
  beats: Beat[];
  from: number;
  to: number;
  live?: boolean;
  laneHeight?: number;
  format?: (value: number) => string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<{ x: number; y: number } | null>(null);

  const gutter = 124;
  const right = 16;
  const axis = 16;
  const height = Math.max(1, lanes.length) * laneHeight + axis;
  const span = Math.max(1, to - from);
  const inner = Math.max(1, width - gutter - right);
  const x = (t: number) => gutter + ((t - from) / span) * inner;
  const laneIndex = new Map(lanes.map((lane, index) => [lane.key, index]));
  const mid = (index: number) => index * laneHeight + laneHeight / 2;
  const colorOf = (index: number) => lanes[index]?.color ?? SERIES[index % SERIES.length];

  const shown = beats.filter((beat) => laneIndex.has(beat.lane) && beat.t >= from && beat.t <= to);
  const biggest = Math.max(1, ...shown.map((beat) => Math.abs(beat.to - beat.from)));
  const reach = laneHeight / 2 - 3;
  const amplitude = (beat: Beat) =>
    Math.max(reach * 0.45, (reach * Math.abs(beat.to - beat.from)) / biggest);

  /** A QRS complex, the way a monitor draws one: a small dip, the spike, a short overshoot,
   *  and back to the line. Up on screen for a rise, down for a cut. */
  const complex = (beat: Beat, index: number) => {
    const cx0 = x(beat.t);
    const m = mid(index);
    const a = amplitude(beat);
    const dir = beat.to > beat.from ? -1 : 1;
    return [
      `M${cx0 - 8},${m}`,
      `L${cx0 - 4},${m}`,
      `L${cx0 - 3},${m - dir * 2}`,
      `L${cx0 - 1},${m + dir * a}`,
      `L${cx0 + 1},${m - dir * a * 0.4}`,
      `L${cx0 + 3},${m}`,
      `L${cx0 + 8},${m}`,
    ].join(" ");
  };

  const counts = lanes.map((lane) => {
    const own = shown.filter((beat) => beat.lane === lane.key);
    return {
      up: own.filter((beat) => beat.to > beat.from).length,
      down: own.filter((beat) => beat.to < beat.from).length,
    };
  });

  const nearest =
    hover === null
      ? null
      : shown.reduce<{ beat: Beat; dist: number } | null>((best, beat) => {
          const index = laneIndex.get(beat.lane) ?? 0;
          const inLane = hover.y >= index * laneHeight && hover.y < (index + 1) * laneHeight;
          const dist = Math.abs(x(beat.t) - hover.x);
          return inLane && dist <= 7 && (!best || dist < best.dist) ? { beat, dist } : best;
        }, null)?.beat ?? null;

  const tickCount = width > 640 ? 6 : 4;
  const ticks = Array.from({ length: tickCount }, (_, index) => from + (span * index) / (tickCount - 1));

  return (
    <div ref={ref} className="relative w-full select-none" style={{ height }}>
      {width > 0 && (
        <>
          <svg
            width={width}
            height={height}
            role="img"
            aria-label="Price moves per buyer over the window"
            onMouseLeave={() => setHover(null)}
            onMouseMove={(event) =>
              setHover({ x: event.nativeEvent.offsetX, y: event.nativeEvent.offsetY })
            }
          >
            {/* The paper: a faint vertical rule at each time tick, through every lane. */}
            {ticks.map((tick, index) => (
              <line
                key={`grid-${index}`}
                x1={x(tick)}
                x2={x(tick)}
                y1={0}
                y2={height - axis}
                stroke="var(--c-line)"
                strokeWidth={1}
                strokeDasharray="1 4"
              />
            ))}

            {lanes.map((lane, index) => (
              <g key={lane.key}>
                {index > 0 && (
                  <line
                    x1={0}
                    x2={width}
                    y1={index * laneHeight + 0.5}
                    y2={index * laneHeight + 0.5}
                    stroke="var(--c-line)"
                    strokeWidth={1}
                  />
                )}
                <text
                  x={4}
                  y={mid(index) - 1}
                  fontSize={11}
                  fontWeight={600}
                  fill="var(--c-ink)"
                >
                  {lane.label.length > 17 ? `${lane.label.slice(0, 16)}…` : lane.label}
                </text>
                <text
                  x={4}
                  y={mid(index) + 10}
                  fontSize={9.5}
                  fontFamily="var(--font-mono, ui-monospace, monospace)"
                  fill="var(--c-muted)"
                >
                  <tspan fill="var(--c-good)">▲{counts[index].up}</tspan>
                  <tspan dx={6} fill="var(--c-bad)">
                    ▼{counts[index].down}
                  </tspan>
                  {counts[index].up + counts[index].down === 0 && (
                    <tspan dx={6} fill="var(--c-faint)">
                      no move
                    </tspan>
                  )}
                </text>
                {/* The line itself. Flat is a reading: nothing moved. */}
                <line
                  x1={gutter}
                  x2={width - right}
                  y1={mid(index) + 0.5}
                  y2={mid(index) + 0.5}
                  stroke={colorOf(index)}
                  strokeWidth={1}
                  strokeOpacity={0.55}
                />
              </g>
            ))}

            {shown.map((beat) => {
              const index = laneIndex.get(beat.lane) ?? 0;
              const up = beat.to > beat.from;
              return (
                <path
                  key={`${beat.lane}:${beat.t}:${beat.to}`}
                  className="draw"
                  d={complex(beat, index)}
                  fill="none"
                  stroke={up ? "var(--c-good)" : "var(--c-bad)"}
                  strokeWidth={beat === nearest ? 2.4 : 1.6}
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  pathLength={1}
                  strokeDasharray={1}
                  strokeDashoffset={1}
                />
              );
            })}

            {/* Now: the right edge, and named. */}
            <line
              x1={x(to) + 0.5}
              x2={x(to) + 0.5}
              y1={0}
              y2={height - axis}
              stroke="var(--c-line-strong)"
              strokeWidth={1}
            />
            {ticks.map((tick, index) => (
              <text
                key={`tick-${index}`}
                x={x(tick)}
                y={height - 4}
                textAnchor={index === 0 ? "start" : index === ticks.length - 1 ? "end" : "middle"}
                fontSize={9.5}
                fill="var(--c-faint)"
              >
                {index === ticks.length - 1 ? "now" : tickLabel(tick, span)}
              </text>
            ))}
          </svg>

          {lanes.map((lane, index) => (
            <Head key={lane.key} x={x(to)} y={mid(index)} color={colorOf(index)} live={live} />
          ))}

          {nearest !== null && (
            <Tip x={x(nearest.t)} y={mid(laneIndex.get(nearest.lane) ?? 0)} width={width}>
              <span className="font-semibold text-ink">{nearest.label}</span>
              <span className="ml-1.5 font-mono tabular-nums text-muted">{format(nearest.from)}</span>
              <span className="mx-1 text-faint">→</span>
              <span
                className={cx(
                  "font-mono font-semibold tabular-nums",
                  nearest.to > nearest.from ? "text-good" : "text-bad",
                )}
              >
                {format(nearest.to)}
              </span>
              {nearest.hint && <span className="ml-1.5 text-muted">{nearest.hint}</span>}
            </Tip>
          )}
        </>
      )}
    </div>
  );
}

/* ====================================================================== trace */

/**
 * One country, every buyer, as steps on an axis that follows the values. Every move is a
 * marker — ▲ for a rise, ▼ for a cut — and the line ends at *now* with a live head. Dots are
 * the moments that are not lines: a sale, at the price actually paid.
 */
export function Trace({
  series,
  dots = [],
  height = 170,
  format = (value: number) => String(value),
  from,
  to,
  live = false,
}: {
  series: TraceSeries[];
  dots?: TraceDot[];
  height?: number;
  format?: (value: number) => string;
  from: number;
  to: number;
  live?: boolean;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);

  const gutter = 48;
  const right = 16;
  const axis = 16;
  const top = 8;
  const plot = height - axis;
  const drawn = series
    .filter((entry) => entry.points.length > 0)
    .map((entry) => ({ ...entry, points: [...entry.points].sort((a, b) => a.t - b.t) }));
  const values = [
    ...drawn.flatMap((entry) => entry.points.map((point) => point.value)),
    ...dots.map((dot) => dot.value),
  ];
  const span = Math.max(1, to - from);
  const { lo, hi, ticks } = followingScale(values);
  const inner = Math.max(1, width - gutter - right);
  const x = (t: number) => gutter + ((Math.min(Math.max(t, from), to) - from) / span) * inner;
  const y = (value: number) => top + (1 - (value - lo) / (hi - lo)) * (plot - top - 4);
  const colorOf = (index: number, entry?: TraceSeries) =>
    entry?.color ?? SERIES[index % SERIES.length];
  const colorByKey = new Map(drawn.map((entry, index) => [entry.key, colorOf(index, entry)]));

  const stepPath = (entry: TraceSeries) => {
    const pts = entry.points;
    let d = `M${x(pts[0].t)},${y(pts[0].value)}`;
    for (let index = 1; index < pts.length; index++) {
      d += ` L${x(pts[index].t)},${y(pts[index - 1].value)} L${x(pts[index].t)},${y(pts[index].value)}`;
    }
    if (pts[pts.length - 1].t < to) d += ` L${x(to)},${y(pts[pts.length - 1].value)}`;
    return d;
  };
  const valueAt = (entry: TraceSeries, t: number): number | null => {
    let value: number | null = null;
    for (const point of entry.points) {
      if (point.t <= t) value = point.value;
      else break;
    }
    return value;
  };

  type Move = { entry: TraceSeries; index: number; t: number; from: number; to: number };
  const moves: Move[] = drawn.flatMap((entry, index) =>
    entry.points
      .slice(1)
      .map((point, i) => ({ entry, index, t: point.t, from: entry.points[i].value, to: point.value }))
      .filter((move) => move.from !== move.to && move.t >= from),
  );

  const hoverT = hover === null ? null : from + ((hover - gutter) / inner) * span;
  const nearestMove =
    hover === null
      ? null
      : moves.reduce<{ move: Move; dist: number } | null>((best, move) => {
          const dist = Math.abs(x(move.t) - hover);
          return dist <= 8 && (!best || dist < best.dist) ? { move, dist } : best;
        }, null)?.move ?? null;
  const nearestDot =
    hover === null || nearestMove !== null
      ? null
      : dots.reduce<{ dot: TraceDot; dist: number } | null>((best, dot) => {
          const dist = Math.abs(x(dot.t) - hover);
          return dist <= 8 && (!best || dist < best.dist) ? { dot, dist } : best;
        }, null)?.dot ?? null;

  const tickCount = width > 640 ? 6 : 4;
  const timeTicks = Array.from(
    { length: tickCount },
    (_, index) => from + (span * index) / (tickCount - 1),
  );

  if (!drawn.length) return null;

  return (
    <div ref={ref} className="relative w-full select-none" style={{ height }}>
      {width > 0 && (
        <>
          <svg
            width={width}
            height={height}
            role="img"
            aria-label="Each buyer's price for this country over the window"
            onMouseLeave={() => setHover(null)}
            onMouseMove={(event) => setHover(event.nativeEvent.offsetX)}
          >
            {ticks.map((tick) => (
              <g key={`y-${tick}`}>
                <line
                  x1={gutter}
                  x2={width - right}
                  y1={y(tick) + 0.5}
                  y2={y(tick) + 0.5}
                  stroke={tick === lo ? "var(--c-line-strong)" : "var(--c-line)"}
                  strokeWidth={1}
                  strokeDasharray={tick === lo ? undefined : "3 3"}
                />
                <text
                  x={gutter - 6}
                  y={y(tick) + 3.5}
                  textAnchor="end"
                  fontSize={9.5}
                  fontFamily="var(--font-mono, ui-monospace, monospace)"
                  fill="var(--c-faint)"
                >
                  {format(tick)}
                </text>
              </g>
            ))}
            {timeTicks.map((tick, index) => (
              <line
                key={`x-${index}`}
                x1={x(tick)}
                x2={x(tick)}
                y1={top}
                y2={plot}
                stroke="var(--c-line)"
                strokeWidth={1}
                strokeDasharray="1 4"
              />
            ))}
            <line
              x1={x(to) + 0.5}
              x2={x(to) + 0.5}
              y1={top}
              y2={plot}
              stroke="var(--c-line-strong)"
              strokeWidth={1}
            />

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

            {moves.map((move) => {
              const mx = x(move.t);
              const my = y(move.to);
              const up = move.to > move.from;
              const big = move === nearestMove;
              const r = big ? 5.5 : 4;
              return (
                <polygon
                  key={`${move.entry.key}:${move.t}`}
                  points={
                    up
                      ? `${mx},${my - r} ${mx - r},${my + r * 0.6} ${mx + r},${my + r * 0.6}`
                      : `${mx},${my + r} ${mx - r},${my - r * 0.6} ${mx + r},${my - r * 0.6}`
                  }
                  fill={up ? "var(--c-good)" : "var(--c-bad)"}
                  stroke="var(--c-surface)"
                  strokeWidth={1}
                />
              );
            })}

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

            {hover !== null && hoverT !== null && nearestMove === null && nearestDot === null && (
              <>
                <line
                  x1={hover}
                  x2={hover}
                  y1={top}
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

            {timeTicks.map((tick, index) => (
              <text
                key={`t-${index}`}
                x={x(tick)}
                y={height - 4}
                textAnchor={index === 0 ? "start" : index === timeTicks.length - 1 ? "end" : "middle"}
                fontSize={9.5}
                fill="var(--c-faint)"
              >
                {index === timeTicks.length - 1 ? "now" : tickLabel(tick, span)}
              </text>
            ))}
          </svg>

          {drawn.map((entry, index) => {
            const last = entry.points[entry.points.length - 1];
            return (
              <Head
                key={entry.key}
                x={x(to)}
                y={y(last.value)}
                color={colorOf(index, entry)}
                live={live}
              />
            );
          })}

          {nearestMove !== null && (
            <Tip x={x(nearestMove.t)} y={y(nearestMove.to)} width={width}>
              <span className="font-semibold text-ink">{nearestMove.entry.label}</span>
              <span className="ml-1.5 font-mono tabular-nums text-muted">{format(nearestMove.from)}</span>
              <span className="mx-1 text-faint">→</span>
              <span
                className={cx(
                  "font-mono font-semibold tabular-nums",
                  nearestMove.to > nearestMove.from ? "text-good" : "text-bad",
                )}
              >
                {format(nearestMove.to)}
              </span>
              <span className="ml-1.5 text-muted">{whenLabel(nearestMove.t)}</span>
            </Tip>
          )}
          {nearestDot !== null && (
            <Tip x={x(nearestDot.t)} y={y(nearestDot.value)} width={width}>
              <span className="font-semibold text-ink">{nearestDot.label}</span>
              {nearestDot.hint && <span className="ml-1.5 text-muted">{nearestDot.hint}</span>}
            </Tip>
          )}
          {hover !== null && hoverT !== null && nearestMove === null && nearestDot === null && (
            <Tip x={hover} y={top} width={width}>
              <span className="text-muted">{whenLabel(hoverT)}</span>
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
  );
}
