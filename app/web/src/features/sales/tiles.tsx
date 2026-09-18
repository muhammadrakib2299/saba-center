/**
 * What the four tiles on Sales draw under their figures (§266).
 *
 * The operator's read of the old row, 2026-09-18: *Sales 22 · 20 confirmed*, *Verified $16.75 ·
 * 20 sales the buyer confirmed*, *Waiting $0.50 · 2 still inside the window*, *Refused $0.00 ·
 * no sale in this window was refused* — "make it more informative and more useful and user
 * friendly". Two tiles said one count twice, the money agreed was on none of them, the tile about
 * money still coming could not say *when*, and a zero cost a sentence. What each tile draws now
 * answers the question its figure raises:
 *
 * - **Sales** — what is this made of? A bar split verified · waiting · refused, counted.
 * - **Verified** — how much of it is in? The share confirmed, as a bar.
 * - **Waiting** — when does it land? The next two sales due, each on its own live clock.
 * - **Refused** — why? The buyers' own words, counted.
 */

import type { SaleRow } from "../../api/client";
import { Countdown, useSecondClock } from "../../components/clock";
import { saidWord } from "../../components/sale";
import { Flag, cx } from "../../components/ui";
import { Tooltip } from "../../components/tooltip";

type Tone = "good" | "warn" | "bad" | "neutral";

const TONE_BG: Record<Tone, string> = {
  good: "bg-good",
  warn: "bg-warn",
  bad: "bg-bad",
  neutral: "bg-line-strong",
};

export type Part = { key: string; label: string; count: number; tone: Tone; hint?: string };

/** One bar split by what has happened to the money, and the counts under it in the same colours.
 *  A state with nothing in it keeps its place in the legend at 0 — *0 refused* is news too — and
 *  takes no room in the bar. */
export function Composition({ parts }: { parts: Part[] }) {
  const total = parts.reduce((sum, part) => sum + part.count, 0);
  return (
    <div className="space-y-1.5">
      <div
        role="img"
        aria-label={parts.map((part) => `${part.count} ${part.label}`).join(", ")}
        className="flex h-[6px] w-full gap-px overflow-hidden rounded-full bg-sunken"
      >
        {total > 0 &&
          parts
            .filter((part) => part.count > 0)
            .map((part) => (
              <span
                key={part.key}
                className={cx("h-full transition-[width] duration-500 ease-out", TONE_BG[part.tone])}
                style={{ width: `${(part.count / total) * 100}%` }}
              />
            ))}
      </div>
      <div className="flex flex-wrap gap-x-2.5 gap-y-0.5 text-xs text-muted">
        {parts.map((part) => (
          <span key={part.key} className="inline-flex items-center gap-1">
            <span aria-hidden className={cx("h-[7px] w-[7px] rounded-full", TONE_BG[part.tone])} />
            <span className="font-mono tabular-nums text-ink">{part.count}</span>
            {part.label}
          </span>
        ))}
      </div>
    </div>
  );
}

/** A share of a whole as a bar: *20 of 22*. */
export function Share({ part, whole, tone = "good" }: { part: number; whole: number; tone?: Tone }) {
  const fraction = whole > 0 ? Math.min(1, part / whole) : 0;
  return (
    <div
      role="img"
      aria-label={`${part} of ${whole}`}
      className="h-[6px] w-full overflow-hidden rounded-full bg-sunken"
    >
      <span
        className={cx("block h-full rounded-full transition-[width] duration-500 ease-out", TONE_BG[tone])}
        style={{ width: `${fraction * 100}%` }}
      />
    </div>
  );
}

/** Which buyer pays next, and when — the sales still inside their windows, soonest first, each
 *  on its own clock. The one question the Waiting figure raises that nothing else on the page
 *  answered: the table sorts by it, but only once you open the slice and find the column. */
export function NextDue({
  rows,
  buyerName,
  limit = 2,
}: {
  rows: SaleRow[];
  buyerName: (key: string) => string;
  limit?: number;
}) {
  const now = useSecondClock();
  const due = rows
    .filter(
      (row) =>
        !row.verified_at &&
        !row.rejected_at &&
        !row.blocked_at &&
        row.verification_deadline_at !== null &&
        Date.parse(row.verification_deadline_at) > now,
    )
    .sort(
      (a, b) =>
        Date.parse(a.verification_deadline_at as string) -
        Date.parse(b.verification_deadline_at as string),
    );
  if (due.length === 0) return null;
  return (
    <ul className="space-y-1">
      {due.slice(0, limit).map((row) => {
        const left = Date.parse(row.verification_deadline_at as string) - now;
        const stamp = new Date(row.verification_deadline_at as string).toLocaleString();
        return (
          <li key={row.id}>
            <Tooltip tip={`${buyerName(row.buyer)} confirms ${row.phone_masked} by ${stamp}.`}>
              <span className="flex items-center justify-between gap-2 text-xs">
                <span className="flex min-w-0 items-center gap-1.5 text-muted">
                  <Flag iso={row.country_iso} />
                  <span className="truncate">{buyerName(row.buyer)}</span>
                </span>
                <Countdown ms={left} tone={left < 3_600_000 ? "warn" : "neutral"} />
              </span>
            </Tooltip>
          </li>
        );
      })}
      {due.length > limit && (
        <li className="text-xs text-faint">+{due.length - limit} more waiting</li>
      )}
    </ul>
  );
}

/** Why the refused ones were refused, in the buyers' own words, counted: *spam 2 · frozen 1*. */
export function Reasons({ rows }: { rows: SaleRow[] }) {
  const counts = new Map<string, number>();
  for (const row of rows) {
    if (!row.rejected_at) continue;
    const word = saidWord(row.said) || "no reason given";
    counts.set(word, (counts.get(word) ?? 0) + 1);
  }
  if (counts.size === 0) return null;
  return (
    <div className="flex flex-wrap gap-1">
      {[...counts.entries()]
        .sort((a, b) => b[1] - a[1])
        .map(([word, count]) => (
          <span
            key={word}
            className="inline-flex items-center gap-1 rounded-full border border-bad-line bg-bad-soft px-1.5 py-px text-xs text-bad"
          >
            {word}
            <span className="font-mono font-semibold tabular-nums">{count}</span>
          </span>
        ))}
    </div>
  );
}

/** The period in words, for the comparisons: *the 3 days before*. `null` for *All*, which has
 *  no period before it. */
export function periodWords(days: number): string | null {
  if (days >= 3650) return null;
  if (days === 1) return "the 24 hours before";
  return `the ${days} days before`;
}

/** How this window compares with the one before it, as `Stat` draws it: the difference itself —
 *  *▲ 19* sales, *▲ $15.95* — not a percentage. A percentage over a quiet period is noise: the
 *  operator's first look read *+633%* for 22 sales against 3. `null` when there is no earlier
 *  period or nothing changed. */
export function change(
  now: number,
  before: number | undefined,
  format: (value: number) => string,
  label: string,
): { value: number; text: string; label: string } | null {
  if (before === undefined || now === before) return null;
  return { value: now - before, text: format(Math.abs(now - before)), label };
}
