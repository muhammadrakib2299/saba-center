import type { ReactNode } from "react";

import { cx } from "./cx";
import { Tooltip } from "./tooltip";
import { Progress } from "./ui";

/**
 * One connected thing, drawn one way on Connects — a Telegram account you sell from, a proxy
 * account its exits come from (2026-11-09, the operator: *"make the proxy account connections
 * workflows like telegram account workflows, use reusable components"*).
 *
 * The anatomy, top to bottom: who it is and its state, with the one figure that matters most on
 * the right (a balance); four counts; a line of chips; when it was last checked; the error, if
 * there is one; and its actions along the foot. Shared, so the two cards cannot drift apart.
 */

export type CardTone = "good" | "warn" | "bad" | "neutral" | "accent";

const TONE_TEXT: Record<CardTone, string> = {
  good: "text-good",
  warn: "text-warn",
  bad: "text-bad",
  neutral: "text-ink",
  accent: "text-accent",
};

const TONE_DOT: Record<CardTone, string> = {
  good: "bg-good",
  warn: "bg-warn",
  bad: "bg-bad",
  neutral: "bg-line-strong",
  accent: "bg-accent",
};

const METER_TONE: Record<CardTone, "accent" | "good" | "warn" | "bad"> = {
  good: "good",
  warn: "warn",
  bad: "bad",
  neutral: "accent",
  accent: "accent",
};

export type Stat = { label: string; value: ReactNode; tone?: CardTone; tip?: string };

/** Up to four counts in a row: a small label over a mono figure. */
export function StatGrid({ items, className }: { items: Stat[]; className?: string }) {
  return (
    <dl className={cx("grid grid-cols-4 gap-3", className)}>
      {items.map((item) => {
        const cell = (
          <div key={item.label} className="min-w-0">
            <dt className="truncate text-xs text-muted">{item.label}</dt>
            <dd className={cx("truncate font-mono text-lg", TONE_TEXT[item.tone ?? "neutral"])}>{item.value}</dd>
          </div>
        );
        return item.tip ? (
          <Tooltip key={item.label} tip={item.tip}>
            {cell}
          </Tooltip>
        ) : (
          cell
        );
      })}
    </dl>
  );
}

/** When it was last checked, or what the last check found — a dot in its tone, one line. */
export function StatusLine({ tone, children }: { tone: CardTone; children: ReactNode }) {
  return (
    <p className="flex min-w-0 items-center gap-1.5 px-3 pb-2 text-sm text-muted">
      <span className={cx("h-1.5 w-1.5 shrink-0 rounded-full", TONE_DOT[tone])} />
      <span className="min-w-0 truncate">{children}</span>
    </p>
  );
}

export function ConnectionCard({
  avatar,
  title,
  badges,
  meta,
  figure,
  stats,
  children,
  status,
  notice,
  actions,
  tourId,
}: {
  avatar: ReactNode;
  title: ReactNode;
  /** Pills beside the title: the state, and anything else that is one word. */
  badges?: ReactNode;
  /** One line under the title, joined with · by the caller. */
  meta?: ReactNode;
  /** The one figure that matters most, on the right — a balance; `meter` draws how much of it is left. */
  figure?: {
    value: ReactNode;
    tone?: CardTone;
    tip?: ReactNode;
    caption?: ReactNode;
    meter?: { value: number; max: number } | null;
  } | null;
  stats?: Stat[];
  /** A line of chips, or anything else that belongs between the counts and the status. */
  children?: ReactNode;
  status?: ReactNode;
  /** The error or the warning, cut to its fact; the whole sentence is on hover. */
  notice?: { tone: "bad" | "warn"; short: string; full?: string } | null;
  actions?: ReactNode;
  tourId?: string;
}) {
  return (
    <section data-tour={tourId} className="panel flex min-w-0 flex-col overflow-hidden">
      <div className="flex items-start gap-3 p-3">
        {avatar}
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <p className="truncate text-base font-semibold text-ink">{title}</p>
            {badges}
          </div>
          {meta && <p className="truncate text-sm text-muted">{meta}</p>}
        </div>
        {figure && (
          <Tooltip tip={figure.tip}>
            <span className="flex shrink-0 flex-col items-end gap-0.5">
              <span className={cx("font-mono text-lg", TONE_TEXT[figure.tone ?? "good"])}>{figure.value}</span>
              {figure.meter && (
                <span className="block w-24">
                  <Progress value={figure.meter.value} max={figure.meter.max} tone={METER_TONE[figure.tone ?? "good"]} />
                </span>
              )}
              {figure.caption && <span className="text-xs text-faint">{figure.caption}</span>}
            </span>
          </Tooltip>
        )}
      </div>

      {stats && stats.length > 0 && <StatGrid items={stats} className="border-y border-line px-3 py-2" />}

      {children}

      {status}

      {notice && (
        <Tooltip tip={notice.full ?? notice.short} whenClipped={!notice.full}>
          <p
            className={cx(
              "mx-3 mb-2 truncate rounded-control px-2.5 py-1.5 text-xs",
              notice.tone === "bad" ? "bg-bad-soft text-bad" : "bg-warn-soft text-warn",
            )}
          >
            {notice.short}
          </p>
        </Tooltip>
      )}

      {actions && (
        <div className="mt-auto flex items-center gap-0.5 border-t border-line bg-sunken px-2 py-1.5">{actions}</div>
      )}
    </section>
  );
}

/** The middle line of a card: a row of chips, wrapping. */
export function ChipRow({
  children,
  flush = false,
  className,
}: {
  children: ReactNode;
  /** No padding of its own, for a row that sits in a page rather than inside a card. A prop and
   *  not a `p-0` from the caller: competing padding utilities resolve by stylesheet order. */
  flush?: boolean;
  className?: string;
}) {
  return (
    <div className={cx("flex flex-wrap items-center gap-1.5", !flush && "px-3 py-2", className)}>{children}</div>
  );
}

/** One chip: a dot in its tone, a label, and an optional mark after it. */
export function CardChip({
  tone = "neutral",
  icon,
  tip,
  trailing,
  children,
}: {
  tone?: CardTone;
  /** In place of the tone dot: what the chip is about, when a glyph says it better. */
  icon?: ReactNode;
  tip?: ReactNode;
  trailing?: ReactNode;
  children: ReactNode;
}) {
  const chip = (
    <span className="inline-flex max-w-full items-center gap-1.5 rounded-control bg-sunken px-2 py-1 text-xs font-medium text-ink [&_svg]:size-3.5 [&_svg]:text-muted">
      {icon ?? <span className={cx("h-1.5 w-1.5 shrink-0 rounded-full", TONE_DOT[tone])} />}
      <span className="truncate">{children}</span>
      {trailing}
    </span>
  );
  return tip ? <Tooltip tip={tip}>{chip}</Tooltip> : chip;
}
