/**
 * The shared vocabulary: layout, panels, controls, dialogs, cells.
 *
 * Everything visual is decided here once. A page composes these and sets no colours,
 * paddings or font sizes of its own — that is the only way nine screens stay looking like
 * one program.
 *
 * The scale, so it stops being re-invented per screen:
 *
 *   page gutter     16px (px-4)        gap between panels   12px (gap-3)
 *   panel header    12px tall band     panel body           12px (p-3), 0 for tables
 *   table cell      10/6px, 32px row   control height       28px
 *   page title      14px semibold      panel title          12.5px semibold
 *   body            13px               meta                 10.5px uppercase, tracked
 *
 * Tighter than the last pass on purpose: the screens were scrolling for content that could
 * have fitted, and a dense table the operator reads for an hour is worth more than air.
 *
 * Colours are flat tokens from `styles.css`. No alpha, no gradients.
 */

import type { ReactNode } from "react";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";

import * as Icon from "./icons";
import { ICON } from "./icons";

export const cx = (...parts: (string | false | null | undefined)[]) =>
  parts.filter(Boolean).join(" ");

/* ======================================================================== page */

/** Full-height column: a fixed header, one scrolling region, an optional fixed footer.
 *  The window itself never scrolls — that difference is most of what makes this feel like
 *  an application rather than a document. */
export function Page({ children }: { children: ReactNode }) {
  return <div className="flex h-full min-h-0 flex-col">{children}</div>;
}

/**
 * The bar across the top of every screen.
 *
 * Its left padding matches the sidebar's, and its height matches the sidebar's brand block,
 * so the two headers form one continuous band rather than two rectangles that nearly line
 * up. `tools` sits on a second row only when there is something to put there.
 */
export function PageHeader({
  title,
  subtitle,
  icon,
  actions,
  tools,
}: {
  title: string;
  subtitle?: ReactNode;
  icon?: ReactNode;
  actions?: ReactNode;
  tools?: ReactNode;
}) {
  return (
    <header className="shrink-0 border-b border-line bg-surface">
      <div className="flex h-[52px] items-center justify-between gap-4 px-4">
        <div className="flex min-w-0 items-center gap-2.5">
          {icon && <span className="shrink-0 text-muted">{icon}</span>}
          <div className="min-w-0">
            <h1 className="truncate text-[14px] font-semibold leading-tight text-ink">{title}</h1>
            {subtitle && (
              <p className="truncate text-[11.5px] leading-tight text-muted">{subtitle}</p>
            )}
          </div>
        </div>
        {actions && <div className="flex shrink-0 items-center gap-1.5">{actions}</div>}
      </div>
      {tools && (
        <div className="flex flex-wrap items-center gap-1.5 border-t border-line bg-sunken px-4 py-1.5">
          {tools}
        </div>
      )}
    </header>
  );
}

/** A scrolling region. Use when content genuinely grows; prefer `PageFill`. */
export function PageBody({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cx("scroll-area min-h-0 flex-1 bg-app p-3", className)}>{children}</div>
  );
}

/** A region that fills the window exactly. Whatever is inside scrolls, not the page. */
export function PageFill({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cx("min-h-0 flex-1 overflow-hidden bg-app p-3", className)}>{children}</div>
  );
}

/** The status strip at the bottom of the window. Always visible, never scrolls. */
export function Footer({ left, right }: { left?: ReactNode; right?: ReactNode }) {
  return (
    <footer className="flex h-[26px] shrink-0 items-center justify-between gap-4 border-t border-line bg-surface px-4 text-[11px] text-muted">
      <div className="flex min-w-0 items-center gap-3">{left}</div>
      <div className="flex shrink-0 items-center gap-3">{right}</div>
    </footer>
  );
}

/* ====================================================================== panels */

type PanelState = {
  /** First load: the skeleton stands in for the body. */
  loading?: boolean;
  /** A background refetch: a spinner in the header, and the data stays on screen.
   *  Blanking a table every fifteen seconds is how a live screen becomes unreadable. */
  busy?: boolean;
  error?: unknown;
  onRetry?: () => void;
  skeleton?: ReactNode;
};

export function Panel({
  title,
  hint,
  icon,
  actions,
  footer,
  children,
  className,
  bodyClassName,
  fill,
  scroll,
  rise,
  ...state
}: PanelState & {
  title?: ReactNode;
  hint?: ReactNode;
  icon?: ReactNode;
  actions?: ReactNode;
  footer?: ReactNode;
  children: ReactNode;
  className?: string;
  bodyClassName?: string;
  /** Fill the parent's height instead of growing with content. */
  fill?: boolean;
  /** Scroll the body internally. Implied by `fill` for tables. */
  scroll?: boolean;
  /** Stagger index, so a row of panels arrives left to right. */
  rise?: 1 | 2 | 3 | 4;
}) {
  return (
    <section
      className={cx(
        // `min-w-0` matters inside a grid: a child's default `min-width: auto` lets one long
        // unbreakable line push the column past the viewport, and the page then scrolls
        // sideways. Panels never want that.
        "panel flex min-w-0 flex-col overflow-hidden",
        fill && "h-full min-h-0",
        rise && `rise rise-${rise}`,
        !rise && "rise",
        className,
      )}
    >
      {(title || actions) && (
        <div className="flex h-[34px] shrink-0 items-center justify-between gap-3 border-b border-line px-3">
          <div className="flex min-w-0 items-center gap-1.5">
            {icon && <span className="shrink-0 text-faint">{icon}</span>}
            {title && (
              <h2 className="truncate text-[12.5px] font-semibold text-ink">{title}</h2>
            )}
            {state.busy && !state.loading && (
              <Icon.Spinner
                size={11}
                {...ICON}
                className="shrink-0 animate-spin text-faint"
                aria-label="Refreshing"
              />
            )}
            {hint && <span className="truncate text-[11px] text-faint">{hint}</span>}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-1">{actions}</div>}
        </div>
      )}

      <div
        className={cx(
          "min-h-0 flex-1",
          (fill || scroll) && "scroll-area",
          bodyClassName ?? "p-3",
        )}
      >
        {state.loading ? (
          (state.skeleton ?? <SkeletonText />)
        ) : state.error ? (
          <ErrorState error={state.error} onRetry={state.onRetry} />
        ) : (
          children
        )}
      </div>

      {footer && (
        <div className="shrink-0 border-t border-line bg-sunken px-3 py-1.5 text-[11px] text-muted">
          {footer}
        </div>
      )}
    </section>
  );
}

/** A responsive row of panels. Collapses to one column on a narrow window. */
export function Grid({
  cols = 2,
  children,
  className,
}: {
  cols?: 1 | 2 | 3 | 4 | 5 | 6;
  children: ReactNode;
  className?: string;
}) {
  const map = {
    1: "grid-cols-1",
    2: "grid-cols-1 md:grid-cols-2",
    3: "grid-cols-1 sm:grid-cols-2 xl:grid-cols-3",
    4: "grid-cols-2 lg:grid-cols-4",
    5: "grid-cols-2 sm:grid-cols-3 xl:grid-cols-5",
    6: "grid-cols-2 sm:grid-cols-3 xl:grid-cols-6",
  } as const;
  return <div className={cx("grid gap-3", map[cols], className)}>{children}</div>;
}

/** Two columns that each fill the height and scroll on their own. */
export function Split({
  left,
  right,
  ratio = "1fr 1fr",
}: {
  left: ReactNode;
  right: ReactNode;
  ratio?: string;
}) {
  return (
    <div
      className="grid h-full min-h-0 gap-3 max-lg:grid-cols-1 max-lg:grid-rows-[auto_1fr]"
      style={{ gridTemplateColumns: ratio }}
    >
      <div className="flex min-h-0 min-w-0 flex-col gap-3">{left}</div>
      <div className="flex min-h-0 min-w-0 flex-col gap-3">{right}</div>
    </div>
  );
}

/* ======================================================================== tabs */

/** Sections of one screen, so a long page becomes a short one. */
export function Tabs<T extends string>({
  tabs,
  value,
  onChange,
  right,
}: {
  tabs: { value: T; label: string; icon?: ReactNode; count?: number }[];
  value: T;
  onChange: (next: T) => void;
  right?: ReactNode;
}) {
  return (
    <div className="flex shrink-0 items-center justify-between gap-3 border-b border-line">
      <div className="flex min-w-0 items-center gap-0.5 overflow-x-auto scroll-x">
        {tabs.map((tab) => {
          const active = tab.value === value;
          return (
            <button
              key={tab.value}
              type="button"
              onClick={() => onChange(tab.value)}
              aria-current={active}
              className={cx(
                "press relative flex h-[32px] shrink-0 items-center gap-1.5 whitespace-nowrap px-2.5 text-[12.5px] font-medium",
                active ? "text-accent" : "text-muted hover:text-ink",
              )}
            >
              {tab.icon}
              {tab.label}
              {tab.count !== undefined && tab.count > 0 && (
                <span
                  className={cx(
                    "rounded px-1 text-[10px] font-bold tabular-nums",
                    active ? "bg-accent-soft text-accent" : "bg-neutral-soft text-neutral",
                  )}
                >
                  {tab.count}
                </span>
              )}
              {active && (
                <span className="absolute inset-x-1.5 -bottom-px h-[2px] rounded-t bg-accent" />
              )}
            </button>
          );
        })}
      </div>
      {right && <div className="flex shrink-0 items-center gap-1.5 pr-1">{right}</div>}
    </div>
  );
}

/* ======================================================================= stats */

export function Stat({
  label,
  value,
  sub,
  icon,
  tone = "neutral",
  loading,
  onClick,
  chart,
  delta,
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  icon?: ReactNode;
  tone?: "neutral" | "good" | "warn" | "bad" | "accent";
  loading?: boolean;
  onClick?: () => void;
  /** A sparkline or similar, drawn along the bottom. */
  chart?: ReactNode;
  /** Signed change against the previous period. */
  delta?: { value: number; label: string } | null;
}) {
  const toneText = {
    neutral: "text-ink",
    good: "text-good",
    warn: "text-warn",
    bad: "text-bad",
    accent: "text-accent",
  }[tone];

  const body = (
    <>
      <div className="flex items-start justify-between gap-2">
        <span className="truncate text-[10.5px] font-semibold uppercase tracking-[0.05em] text-faint">
          {label}
        </span>
        {icon && <span className="shrink-0 text-faint">{icon}</span>}
      </div>

      {loading ? (
        <div className="mt-2 h-6 w-20 rounded shimmer" />
      ) : (
        <div className="mt-1 flex items-baseline gap-1.5">
          <p className={cx("text-[22px] font-semibold leading-none tabular-nums", toneText)}>
            {value}
          </p>
          {delta && delta.value !== 0 && (
            <span
              className={cx(
                "flex items-center gap-0.5 text-[11px] font-semibold",
                delta.value > 0 ? "text-good" : "text-bad",
              )}
              title={delta.label}
            >
              {delta.value > 0 ? (
                <Icon.Up size={11} {...ICON} />
              ) : (
                <Icon.Down size={11} {...ICON} />
              )}
              {Math.abs(delta.value)}%
            </span>
          )}
        </div>
      )}

      {sub && !loading && (
        <p className="mt-1 line-clamp-2 text-[10.5px] leading-snug text-muted">{sub}</p>
      )}
      {chart && !loading && <div className="mt-1.5">{chart}</div>}
    </>
  );

  const base = "panel rise px-3 py-2.5 text-left";
  return onClick ? (
    <button
      type="button"
      onClick={onClick}
      className={cx(base, "press hover:border-line-strong hover:bg-sunken")}
    >
      {body}
    </button>
  ) : (
    <div className={base}>{body}</div>
  );
}

/* ======================================================================= pills */

/** Status colour is a *pair*: a flat soft background and a strong foreground from the same
 *  family. Both opaque, so the pill reads the same wherever it lands. */
const TONES = {
  good: "bg-good-soft text-good",
  warn: "bg-warn-soft text-warn",
  bad: "bg-bad-soft text-bad",
  info: "bg-info-soft text-info",
  accent: "bg-accent-soft text-accent",
  neutral: "bg-neutral-soft text-neutral",
} as const;

export type Tone = keyof typeof TONES;

const AVAILABILITY_TONE: Record<string, Tone> = {
  sellable: "good",
  unverified: "neutral",
  held: "warn",
  locked_2fa: "warn",
  offered: "accent",
  sold: "info",
  quarantined: "bad",
};

const LIVENESS_TONE: Record<string, Tone> = {
  alive: "good",
  unknown: "neutral",
  dead: "bad",
  banned: "bad",
};

export function Pill({
  value,
  kind = "availability",
  tone,
  title,
  dot,
}: {
  value: string;
  kind?: "availability" | "liveness" | "plain";
  tone?: Tone;
  title?: string;
  /** A leading dot, for states that are also read at a glance from a distance. */
  dot?: boolean;
}) {
  const resolved =
    tone ?? (kind === "liveness" ? LIVENESS_TONE[value] : AVAILABILITY_TONE[value]) ?? "neutral";
  return (
    <span
      title={title}
      className={cx(
        "inline-flex items-center gap-1 whitespace-nowrap rounded px-1.5 py-[2px] text-[10.5px] font-semibold leading-none",
        TONES[resolved],
      )}
    >
      {dot && <span className="h-[5px] w-[5px] rounded-full bg-current" />}
      {value.replace(/_/g, " ")}
    </span>
  );
}

export function Count({ value, tone = "neutral" }: { value: number; tone?: Tone }) {
  return (
    <span
      className={cx(
        "inline-flex h-[17px] min-w-[17px] items-center justify-center rounded px-1 text-[10px] font-bold tabular-nums",
        TONES[tone],
      )}
    >
      {value > 99 ? "99+" : value}
    </span>
  );
}

/* ======================================================================= cells */

/** Masked by default: screens get shared, and recorded. Click reveals for ten seconds. */
export function PhoneCell({ phone, masked }: { phone: string; masked: string }) {
  const [revealed, setRevealed] = useState(false);
  useEffect(() => {
    if (!revealed) return;
    const timer = setTimeout(() => setRevealed(false), 10_000);
    return () => clearTimeout(timer);
  }, [revealed]);

  return (
    <button
      type="button"
      onClick={(event) => {
        event.stopPropagation();
        setRevealed((value) => !value);
      }}
      title={revealed ? "Hide" : "Reveal for 10 seconds"}
      className="press font-mono text-[12px] tabular-nums text-ink hover:text-accent"
    >
      {revealed ? `+${phone}` : masked}
    </button>
  );
}

const FLAG_BASE = 0x1f1e6;

export function flagOf(iso: string): string {
  return String.fromCodePoint(
    ...iso
      .toUpperCase()
      .split("")
      .map((c) => FLAG_BASE + c.charCodeAt(0) - 65),
  );
}

/**
 * Does this machine actually draw country flags?
 *
 * Windows does not ship them. A regional-indicator pair the font cannot compose falls back
 * to two letter tiles, so a flag beside its ISO code reads as the code twice. Measuring
 * settles it: a composed flag is one glyph, narrower than the two letters it is made of.
 */
let flagSupport: boolean | null = null;

function supportsFlagEmoji(): boolean {
  if (flagSupport !== null) return flagSupport;
  try {
    const context = document.createElement("canvas").getContext("2d");
    if (!context) return (flagSupport = false);
    context.font = "16px sans-serif";
    const composed = context.measureText(flagOf("US")).width;
    const letters = context.measureText(String.fromCodePoint(FLAG_BASE)).width * 2;
    flagSupport = letters > 0 && composed < letters * 0.9;
  } catch {
    flagSupport = false;
  }
  return flagSupport;
}

/** A flag where the machine can draw one, nothing where it cannot — the code beside it
 *  already carries the information. */
export function Flag({ iso, className }: { iso: string; className?: string }) {
  if (!iso || !supportsFlagEmoji()) return null;
  return <span className={cx("mr-1.5", className)}>{flagOf(iso)}</span>;
}

export function CountryCell({ iso, source }: { iso: string | null; source?: string }) {
  if (!iso) {
    return (
      <span
        className="text-faint"
        title="No reliable country — excluded from country-targeted runs (R4)"
      >
        ??
      </span>
    );
  }
  return (
    <span
      className="whitespace-nowrap"
      title={source === "sidecar" ? "from the sidecar, not the number" : undefined}
    >
      <Flag iso={iso} />
      <span className="font-medium uppercase text-ink">{iso}</span>
      {source === "sidecar" && (
        <span className="ml-1 text-warn" title="sidecar fallback">
          *
        </span>
      )}
    </span>
  );
}

export function RelativeTime({ value }: { value: string | null }) {
  if (!value) return <span className="text-faint">never</span>;
  const then = new Date(value);
  const minutes = Math.round((Date.now() - then.getTime()) / 60000);
  const label =
    minutes < 1
      ? "just now"
      : minutes < 60
        ? `${minutes}m ago`
        : minutes < 60 * 24
          ? `${Math.round(minutes / 60)}h ago`
          : `${Math.round(minutes / 1440)}d ago`;
  return <span title={then.toLocaleString()}>{label}</span>;
}

/** Age in seconds, coloured by how stale it is. Price freshness lives or dies on this. */
export function Age({
  seconds,
  warnAfter = 3600,
  badAfter = 21600,
}: {
  seconds: number | null | undefined;
  warnAfter?: number;
  badAfter?: number;
}) {
  if (seconds === null || seconds === undefined) return <span className="text-faint">never</span>;
  const tone = seconds > badAfter ? "text-bad" : seconds > warnAfter ? "text-warn" : "text-good";
  const label =
    seconds < 90
      ? `${Math.max(seconds, 0)}s`
      : seconds < 5400
        ? `${Math.round(seconds / 60)}m`
        : seconds < 172800
          ? `${Math.round(seconds / 3600)}h`
          : `${Math.round(seconds / 86400)}d`;
  return <span className={cx("tabular-nums", tone)}>{label}</span>;
}

/** Integer cents, formatted. The API never sends a float and neither does this. */
export function money(cents: number | null | undefined, currency = "USD"): string {
  if (cents === null || cents === undefined) return "—";
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(cents);
  const symbol = currency === "USD" ? "$" : `${currency} `;
  return `${sign}${symbol}${Math.floor(abs / 100)}.${String(abs % 100).padStart(2, "0")}`;
}

/** A definition row — label left, value right. */
export function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-line py-1 last:border-0">
      <span className="shrink-0 truncate text-[11.5px] text-muted">{label}</span>
      <span className="min-w-0 truncate text-right text-[12px] text-ink">{children}</span>
    </div>
  );
}

/* ====================================================================== states */

export function EmptyState({
  title,
  hint,
  action,
  icon,
  compact,
}: {
  title: string;
  hint?: string;
  action?: ReactNode;
  icon?: ReactNode;
  compact?: boolean;
}) {
  return (
    <div
      className={cx(
        "flex flex-col items-center justify-center gap-1.5 px-6 text-center",
        compact ? "py-6" : "py-12",
      )}
    >
      {icon && (
        <span className="mb-0.5 flex h-9 w-9 items-center justify-center rounded-full bg-sunken text-faint">
          {icon}
        </span>
      )}
      <p className="text-[12.5px] font-medium text-ink">{title}</p>
      {hint && <p className="max-w-sm text-[11.5px] leading-relaxed text-muted">{hint}</p>}
      {action && <div className="mt-1.5">{action}</div>}
    </div>
  );
}

type Problem = { code: string; detail: string; correlation_id?: string };

export function problemOf(error: unknown): Problem | undefined {
  return (error as { problem?: Problem })?.problem;
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const problem = problemOf(error);
  return (
    <div className="m-2 rounded-[8px] bg-bad-soft p-3">
      <div className="flex items-start gap-2">
        <Icon.Alert size={14} {...ICON} className="mt-0.5 shrink-0 text-bad" />
        <div className="min-w-0 flex-1">
          <p className="text-[12.5px] font-medium text-bad">
            {problem?.detail ?? (error as Error)?.message ?? "Something went wrong."}
          </p>
          {(problem?.code || problem?.correlation_id) && (
            <p className="mt-0.5 font-mono text-[10.5px] text-bad">
              {problem?.code}
              {problem?.correlation_id ? ` · ${problem.correlation_id}` : ""}
            </p>
          )}
          {onRetry && (
            <Button variant="default" size="sm" className="mt-2" onClick={onRetry}>
              <Icon.Refresh size={12} {...ICON} />
              Try again
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}

/* --------------------------------------------------------------- skeletons */

export function SkeletonText({ lines = 4 }: { lines?: number }) {
  const widths = ["w-3/4", "w-full", "w-5/6", "w-2/3", "w-4/5", "w-1/2"];
  return (
    <div className="space-y-2 py-1">
      {Array.from({ length: lines }).map((_, index) => (
        <div key={index} className={cx("h-2.5 rounded shimmer", widths[index % widths.length])} />
      ))}
    </div>
  );
}

export function SkeletonRows({ rows = 10, cols = 5 }: { rows?: number; cols?: number }) {
  const widths = ["w-24", "w-10", "w-16", "w-14", "w-20", "w-12"];
  return (
    <div>
      {Array.from({ length: rows }).map((_, row) => (
        <div key={row} className="flex h-[32px] items-center gap-4 border-b border-line px-3">
          {Array.from({ length: cols }).map((_, col) => (
            <div key={col} className={cx("h-2.5 rounded shimmer", widths[col % widths.length])} />
          ))}
        </div>
      ))}
    </div>
  );
}

export function SkeletonTiles({ count = 4 }: { count?: number }) {
  return (
    <Grid cols={4}>
      {Array.from({ length: count }).map((_, index) => (
        <div key={index} className="panel px-3 py-2.5">
          <div className="h-2 w-14 rounded shimmer" />
          <div className="mt-2.5 h-5 w-16 rounded shimmer" />
          <div className="mt-2 h-2 w-20 rounded shimmer" />
        </div>
      ))}
    </Grid>
  );
}

export function SkeletonChart({ height = 150 }: { height?: number }) {
  const bars = [45, 70, 35, 85, 60, 95, 50, 75, 40, 65, 80, 55];
  return (
    <div className="flex items-end gap-1.5" style={{ height }}>
      {bars.map((value, index) => (
        <div key={index} className="flex-1 rounded-t shimmer" style={{ height: `${value}%` }} />
      ))}
    </div>
  );
}

export function Loading({ label = "Loading", pad = 8 }: { label?: string; pad?: number }) {
  return (
    <div
      className="flex items-center justify-center gap-2 text-[12px] text-muted"
      style={{ padding: `${pad * 4}px 0` }}
    >
      <Icon.Spinner size={13} {...ICON} className="animate-spin" />
      {label}
    </div>
  );
}

/* ==================================================================== controls */

const BUTTON_VARIANTS = {
  primary: "bg-accent text-white hover:bg-accent-hover border border-transparent",
  default: "border border-line-strong bg-surface text-ink hover:bg-sunken",
  danger: "bg-bad text-white hover:opacity-90 border border-transparent",
  subtle: "border border-transparent bg-sunken text-ink hover:bg-neutral-soft",
  ghost: "border border-transparent text-muted hover:bg-sunken hover:text-ink",
} as const;

const BUTTON_SIZES = {
  sm: "h-[24px] gap-1 px-1.5 text-[11.5px]",
  md: "h-[28px] gap-1.5 px-2.5 text-[12px]",
  lg: "h-[34px] gap-2 px-3.5 text-[13px]",
} as const;

export function Button({
  variant = "default",
  size = "md",
  className,
  loading,
  children,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: keyof typeof BUTTON_VARIANTS;
  size?: keyof typeof BUTTON_SIZES;
  loading?: boolean;
}) {
  return (
    <button
      {...props}
      disabled={props.disabled || loading}
      className={cx(
        "press inline-flex items-center justify-center rounded-[7px] font-medium",
        "disabled:cursor-not-allowed disabled:opacity-45",
        BUTTON_SIZES[size],
        BUTTON_VARIANTS[variant],
        className,
      )}
    >
      {loading && <Icon.Spinner size={12} {...ICON} className="animate-spin" />}
      {children}
    </button>
  );
}

export function IconButton({
  label,
  className,
  active,
  size = "md",
  children,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  label: string;
  active?: boolean;
  size?: "sm" | "md";
}) {
  return (
    <button
      {...props}
      title={label}
      aria-label={label}
      className={cx(
        "press inline-flex items-center justify-center rounded-[7px]",
        size === "sm" ? "h-[24px] w-[24px]" : "h-[28px] w-[28px]",
        active ? "bg-accent-soft text-accent" : "text-muted hover:bg-sunken hover:text-ink",
        "disabled:cursor-not-allowed disabled:opacity-45",
        className,
      )}
    >
      {children}
    </button>
  );
}

export function Field({
  label,
  hint,
  error,
  children,
}: {
  label: string;
  hint?: ReactNode;
  error?: string | null;
  children: ReactNode;
}) {
  return (
    <label className="block">
      <span className="mb-1 block text-[10.5px] font-semibold uppercase tracking-[0.05em] text-faint">
        {label}
      </span>
      {children}
      {error ? (
        <span className="mt-1 block text-[11px] text-bad">{error}</span>
      ) : (
        hint && <span className="mt-1 block text-[11px] leading-snug text-muted">{hint}</span>
      )}
    </label>
  );
}

export const inputClass =
  "h-[28px] w-full rounded-[7px] border border-line-strong bg-surface px-2 text-[12.5px] text-ink " +
  "placeholder:text-faint outline-none transition-colors focus:border-accent";

export const selectClass = cx(inputClass, "cursor-pointer pr-6");

export function SearchInput({
  value,
  onChange,
  placeholder = "Search",
  className,
  autoFocus,
}: {
  value: string;
  onChange: (next: string) => void;
  placeholder?: string;
  className?: string;
  autoFocus?: boolean;
}) {
  return (
    <div className={cx("relative", className)}>
      <Icon.Search
        size={12}
        {...ICON}
        className="pointer-events-none absolute left-2 top-1/2 -translate-y-1/2 text-faint"
      />
      <input
        value={value}
        autoFocus={autoFocus}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
        className={cx(inputClass, "pl-[26px]", value && "pr-6")}
      />
      {value && (
        <button
          type="button"
          onClick={() => onChange("")}
          aria-label="Clear"
          className="press absolute right-1.5 top-1/2 -translate-y-1/2 rounded p-0.5 text-faint hover:text-ink"
        >
          <Icon.X size={11} {...ICON} />
        </button>
      )}
    </div>
  );
}

/** Mutually exclusive choices, all visible. Better than a dropdown at five or fewer. */
export function Segmented<T extends string>({
  options,
  value,
  onChange,
}: {
  options: { value: T; label: ReactNode; title?: string }[];
  value: T;
  onChange: (next: T) => void;
}) {
  return (
    <div className="inline-flex rounded-[7px] border border-line-strong bg-sunken p-[2px]">
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          title={option.title}
          onClick={() => onChange(option.value)}
          aria-pressed={value === option.value}
          className={cx(
            "press inline-flex h-[22px] items-center gap-1 rounded-[5px] px-2 text-[11.5px] font-medium",
            value === option.value
              ? "bg-surface text-ink shadow-sm"
              : "text-muted hover:text-ink",
          )}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

export function Toggle({
  checked,
  onChange,
  label,
  disabled,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label?: string;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cx(
        "relative inline-flex h-[17px] w-[30px] shrink-0 items-center rounded-full transition-colors",
        checked ? "bg-accent" : "bg-line-strong",
        disabled && "cursor-not-allowed opacity-45",
      )}
    >
      <span
        className={cx(
          "inline-block h-[13px] w-[13px] rounded-full bg-white transition-transform",
          checked ? "translate-x-[15px]" : "translate-x-[2px]",
        )}
      />
    </button>
  );
}

export function Checkbox({
  checked,
  onChange,
  label,
  indeterminate,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label?: string;
  indeterminate?: boolean;
}) {
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (ref.current) ref.current.indeterminate = !!indeterminate && !checked;
  }, [indeterminate, checked]);

  const input = (
    <input
      ref={ref}
      type="checkbox"
      checked={checked}
      onChange={(event) => onChange(event.target.checked)}
      className="h-[13px] w-[13px] cursor-pointer accent-[var(--c-accent)]"
    />
  );

  if (!label) return input;
  return (
    <label
      className={cx(
        "press inline-flex h-[26px] cursor-pointer select-none items-center gap-1.5 rounded-[7px] border px-2 text-[11.5px]",
        checked
          ? "border-accent bg-accent-soft text-accent"
          : "border-line-strong bg-surface text-muted hover:text-ink",
      )}
    >
      {input}
      {label}
    </label>
  );
}

/* ==================================================================== dropdown */

/**
 * A popover anchored to its trigger. Closes on outside click, Escape, or a choice.
 *
 * `side` matters more than it looks: the shell clips everything that leaves the window, so
 * a trigger sitting at the bottom of the sidebar opens a panel nobody can see. Anchored
 * upward, it opens into the space that actually exists.
 */
export function Dropdown({
  trigger,
  children,
  align = "right",
  side = "bottom",
  width = 260,
}: {
  trigger: (props: { open: boolean; toggle: () => void }) => ReactNode;
  children: (close: () => void) => ReactNode;
  align?: "left" | "right";
  side?: "bottom" | "top";
  width?: number;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (event: MouseEvent) => {
      if (box.current && !box.current.contains(event.target as Node)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div ref={box} className="relative">
      {trigger({ open, toggle: () => setOpen((value) => !value) })}
      {open && (
        <div
          className={cx(
            "pop pop-in absolute z-50 overflow-hidden",
            align === "right" ? "right-0" : "left-0",
            side === "top" ? "bottom-full mb-1.5 origin-bottom" : "top-full mt-1.5",
          )}
          style={{ width }}
        >
          {children(() => setOpen(false))}
        </div>
      )}
    </div>
  );
}

export function MenuItem({
  icon,
  children,
  onClick,
  tone,
}: {
  icon?: ReactNode;
  children: ReactNode;
  onClick?: () => void;
  tone?: "danger";
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cx(
        "press flex w-full items-center gap-2 px-2.5 py-1.5 text-left text-[12.5px]",
        tone === "danger" ? "text-bad hover:bg-bad-soft" : "text-ink hover:bg-sunken",
      )}
    >
      {icon && <span className="shrink-0 text-faint">{icon}</span>}
      {children}
    </button>
  );
}

/* ===================================================================== dialogs */

function useDismiss(onClose: () => void) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
}

export function Modal({
  title,
  subtitle,
  onClose,
  children,
  footer,
  width = "md",
  icon,
  bodyClassName,
}: {
  title: string;
  subtitle?: ReactNode;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  width?: "sm" | "md" | "lg" | "xl";
  icon?: ReactNode;
  bodyClassName?: string;
}) {
  useDismiss(onClose);
  const max = { sm: "max-w-sm", md: "max-w-lg", lg: "max-w-2xl", xl: "max-w-4xl" }[width];

  return (
    <div
      className="scrim-in fixed inset-0 z-50 flex items-center justify-center p-4"
      style={{ background: "var(--scrim)" }}
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onClick={(event) => event.stopPropagation()}
        className={cx("pop dialog-in flex max-h-[88vh] w-full flex-col", max)}
      >
        <div className="flex shrink-0 items-start justify-between gap-4 border-b border-line px-4 py-3">
          <div className="flex min-w-0 items-start gap-2.5">
            {icon && <span className="mt-px shrink-0 text-accent">{icon}</span>}
            <div className="min-w-0">
              <h2 className="text-[13.5px] font-semibold leading-tight text-ink">{title}</h2>
              {subtitle && (
                <p className="mt-1 text-[11.5px] leading-snug text-muted">{subtitle}</p>
              )}
            </div>
          </div>
          <IconButton label="Close" onClick={onClose} className="-mr-1 -mt-0.5">
            <Icon.X size={14} {...ICON} />
          </IconButton>
        </div>

        <div className={cx("scroll-area min-h-0 flex-1", bodyClassName ?? "px-4 py-3.5")}>
          {children}
        </div>

        {footer && (
          <div className="flex shrink-0 items-center justify-end gap-2 border-t border-line bg-sunken px-4 py-2.5">
            {footer}
          </div>
        )}
      </div>
    </div>
  );
}

export function Drawer({
  title,
  subtitle,
  onClose,
  children,
  footer,
  width = "max-w-xl",
}: {
  title: string;
  subtitle?: ReactNode;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  width?: string;
}) {
  useDismiss(onClose);
  return (
    <div
      className="scrim-in fixed inset-0 z-40 flex justify-end"
      style={{ background: "var(--scrim)" }}
      onClick={onClose}
    >
      <aside
        onClick={(event) => event.stopPropagation()}
        className={cx(
          "drawer-in flex h-full w-full flex-col border-l border-line bg-surface shadow-2xl",
          width,
        )}
      >
        <div className="flex shrink-0 items-start justify-between gap-3 border-b border-line px-4 py-3">
          <div className="min-w-0">
            <h2 className="truncate font-mono text-[13px] font-semibold text-ink">{title}</h2>
            {subtitle && <p className="mt-0.5 text-[11.5px] text-muted">{subtitle}</p>}
          </div>
          <IconButton label="Close" onClick={onClose} className="-mr-1">
            <Icon.X size={14} {...ICON} />
          </IconButton>
        </div>
        <div className="scroll-area min-h-0 flex-1 p-4">{children}</div>
        {footer && (
          <div className="flex shrink-0 items-center justify-end gap-2 border-t border-line bg-sunken px-4 py-2.5">
            {footer}
          </div>
        )}
      </aside>
    </div>
  );
}

/**
 * The confirmation dialog.
 *
 * The browser's own `confirm()` is never used: it cannot say which accounts, cannot colour
 * the destructive choice, cannot be read by a screen reader in this app's voice, and on
 * Windows it steals focus from the whole window. When the thing being confirmed destroys
 * something, `phrase` demands it be typed out — a reflex click cannot get past that.
 */
export function ConfirmDialog({
  title,
  body,
  confirmLabel = "Confirm",
  cancelLabel = "Cancel",
  tone = "default",
  phrase,
  loading,
  onConfirm,
  onCancel,
  icon,
}: {
  title: string;
  body: ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  tone?: "default" | "danger";
  /** When set, the operator must type this before the button enables. */
  phrase?: string | null;
  loading?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
  icon?: ReactNode;
}) {
  const [typed, setTyped] = useState("");
  const inputId = useId();
  const blocked = !!phrase && typed.trim() !== phrase;

  return (
    <Modal
      width="sm"
      title={title}
      icon={icon ?? (tone === "danger" ? <Icon.Alert size={16} {...ICON} /> : undefined)}
      onClose={onCancel}
      footer={
        <>
          <Button onClick={onCancel} disabled={loading}>
            {cancelLabel}
          </Button>
          <Button
            variant={tone === "danger" ? "danger" : "primary"}
            loading={loading}
            disabled={blocked}
            onClick={onConfirm}
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="text-[12.5px] leading-relaxed text-ink">{body}</div>
      {phrase && (
        <div className="mt-3">
          <label
            htmlFor={inputId}
            className="mb-1 block text-[10.5px] font-semibold uppercase tracking-[0.05em] text-faint"
          >
            Type “{phrase}” to continue
          </label>
          <input
            id={inputId}
            autoFocus
            className={inputClass}
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
          />
        </div>
      )}
    </Modal>
  );
}

/* ==================================================================== measure */

/** Width of an element, tracked. Charts need it; nothing else should guess. */
export function useWidth<T extends HTMLElement>() {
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

/** Re-render on an interval so relative times stay honest without a refetch. */
export function useTicker(ms = 30_000) {
  const [, setTick] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setTick((value) => value + 1), ms);
    return () => clearInterval(timer);
  }, [ms]);
}
