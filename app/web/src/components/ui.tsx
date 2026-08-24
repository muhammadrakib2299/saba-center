/**
 * The shared vocabulary: layout, panels, tables, pills, controls, dialogs.
 *
 * Everything visual is decided here once. A page composes these and sets no colours,
 * paddings or font sizes of its own — that is the only way eight screens stay looking like
 * one program.
 *
 * The scale, so it stops being re-invented per screen:
 *
 *   page padding    20px (p-5)        gap between panels   16px (gap-4)
 *   panel header    16/12px           panel body           16px (p-4), 0 for tables
 *   table cell      12/8px, 34px row  control height       30px (h-[30px])
 *   page title      15px semibold     panel title          13px semibold
 *   body            13px              meta                 11px, uppercase, tracked
 *
 * Colours are solid, from `styles.css`. There is not one alpha value in this file: a pill
 * over a hovered row must be the same colour as a pill over a white one, or the eye reads
 * two states where there is one.
 */

import type { ReactNode } from "react";
import { useEffect, useState } from "react";

import { Alert, Refresh, Search as SearchIcon, Spinner, X } from "./icons";

export const cx = (...parts: (string | false | null | undefined)[]) =>
  parts.filter(Boolean).join(" ");

/* ======================================================================== page */

/** Full-height column: a fixed header, then one scrolling region. The window never
 *  scrolls — panels do. That difference is most of what makes this feel like an
 *  application rather than a document. */
export function Page({ children }: { children: ReactNode }) {
  return <div className="flex h-full min-h-0 flex-col">{children}</div>;
}

export function PageHeader({
  title,
  subtitle,
  icon,
  actions,
  children,
}: {
  title: string;
  subtitle?: ReactNode;
  icon?: ReactNode;
  actions?: ReactNode;
  /** A filter row under the title. Part of the fixed header, so it never scrolls away. */
  children?: ReactNode;
}) {
  return (
    <header className="shrink-0 border-b border-line bg-surface px-5 pt-4 pb-3">
      <div className="flex items-start justify-between gap-4">
        <div className="flex min-w-0 items-center gap-2.5">
          {icon && <span className="shrink-0 text-muted">{icon}</span>}
          <div className="min-w-0">
            <h1 className="truncate text-[15px] font-semibold leading-tight text-ink">{title}</h1>
            {subtitle && <p className="mt-0.5 text-[12px] leading-snug text-muted">{subtitle}</p>}
          </div>
        </div>
        {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
      </div>
      {children && <div className="mt-3 flex flex-wrap items-center gap-2">{children}</div>}
    </header>
  );
}

/** The one scrolling region on a page. */
export function PageBody({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cx("min-h-0 flex-1 overflow-auto bg-app p-5", className)}>{children}</div>
  );
}

/** A page whose content is a single full-height table: no outer scroll, the table scrolls. */
export function PageTable({ children }: { children: ReactNode }) {
  return <div className="min-h-0 flex-1 overflow-hidden bg-app p-5">{children}</div>;
}

/* ====================================================================== panels */

type PanelState = {
  /** First load. Shows the skeleton in place of the body. */
  loading?: boolean;
  /** A background refetch. Shows a spinner in the header and leaves the data on screen —
   *  blanking a table every 15 seconds is how a live screen becomes unreadable. */
  busy?: boolean;
  error?: unknown;
  onRetry?: () => void;
  /** What to show while loading. Defaults to text lines; tables pass `<SkeletonRows/>`. */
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
  ...state
}: PanelState & {
  title?: string;
  hint?: ReactNode;
  icon?: ReactNode;
  actions?: ReactNode;
  footer?: ReactNode;
  children: ReactNode;
  className?: string;
  bodyClassName?: string;
  /** Fill the parent's height and scroll internally, instead of growing with content. */
  fill?: boolean;
}) {
  return (
    <section
      className={cx(
        // `min-w-0` matters inside a grid: a grid child's default `min-width: auto` lets
        // one long unbreakable line push the whole column past the viewport, and the page
        // then scrolls sideways. Panels never want that.
        "panel flex min-w-0 flex-col overflow-hidden",
        fill && "h-full min-h-0",
        className,
      )}
    >
      {(title || actions) && (
        <div className="flex shrink-0 items-center justify-between gap-3 border-b border-line px-4 py-2.5">
          <div className="flex min-w-0 items-center gap-2">
            {icon && <span className="shrink-0 text-faint">{icon}</span>}
            <h2 className="truncate text-[13px] font-semibold text-ink">{title}</h2>
            {state.busy && !state.loading && (
              <Spinner size={12} className="shrink-0 text-faint" aria-label="Refreshing" />
            )}
            {hint && <span className="truncate text-[11px] text-faint">{hint}</span>}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-1.5">{actions}</div>}
        </div>
      )}

      <div className={cx("min-h-0 flex-1", fill ? "overflow-auto" : "", bodyClassName ?? "p-4")}>
        {state.loading ? (
          (state.skeleton ?? <SkeletonText />)
        ) : state.error ? (
          <ErrorState error={state.error} onRetry={state.onRetry} />
        ) : (
          children
        )}
      </div>

      {footer && (
        <div className="shrink-0 border-t border-line bg-sunken px-4 py-2 text-[11px] text-muted">
          {footer}
        </div>
      )}
    </section>
  );
}

/** A row of panels that share a height. */
export function Grid({ cols = 2, children }: { cols?: 1 | 2 | 3 | 4; children: ReactNode }) {
  const map = {
    1: "grid-cols-1",
    2: "grid-cols-1 lg:grid-cols-2",
    3: "grid-cols-1 md:grid-cols-2 xl:grid-cols-3",
    4: "grid-cols-2 xl:grid-cols-4",
  } as const;
  return <div className={cx("grid gap-4", map[cols])}>{children}</div>;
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
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  icon?: ReactNode;
  tone?: "neutral" | "good" | "warn" | "bad" | "accent";
  loading?: boolean;
  onClick?: () => void;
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
      <div className="flex items-center justify-between gap-2">
        <span className="truncate text-[11px] font-semibold uppercase tracking-[0.04em] text-faint">
          {label}
        </span>
        {icon && <span className="shrink-0 text-faint">{icon}</span>}
      </div>
      {loading ? (
        <div className="mt-2 h-7 w-20 rounded shimmer" />
      ) : (
        <p className={cx("mt-1 text-[26px] font-semibold leading-none tabular-nums", toneText)}>
          {value}
        </p>
      )}
      {sub && !loading && <p className="mt-1.5 text-[11px] leading-snug text-muted">{sub}</p>}
    </>
  );

  const className = "panel px-4 py-3 text-left";
  return onClick ? (
    <button type="button" onClick={onClick} className={cx(className, "hover:border-line-strong")}>
      {body}
    </button>
  ) : (
    <div className={className}>{body}</div>
  );
}

/* ======================================================================= table */

/** A table that scrolls under a header that does not. */
export function TableFrame({ children }: { children: ReactNode }) {
  return <div className="h-full min-h-0 overflow-auto">{children}</div>;
}

export function Th({
  children,
  align = "left",
  width,
}: {
  children?: ReactNode;
  align?: "left" | "right" | "center";
  width?: string;
}) {
  return (
    <th
      style={width ? { width } : undefined}
      className={cx(
        "sticky top-0 z-10 border-b border-line px-3 py-2 font-semibold",
        align === "right" && "text-right",
        align === "center" && "text-center",
        align === "left" && "text-left",
      )}
    >
      {children}
    </th>
  );
}

export function Td({
  children,
  align = "left",
  className,
  title,
}: {
  children?: ReactNode;
  align?: "left" | "right" | "center";
  className?: string;
  title?: string;
}) {
  return (
    <td
      title={title}
      className={cx(
        "border-b border-line px-3 py-1.5 align-middle text-[13px]",
        align === "right" && "text-right",
        align === "center" && "text-center",
        className,
      )}
    >
      {children}
    </td>
  );
}

/* ======================================================================= pills */

/** Status colour is a *pair*: a solid soft background and a strong foreground from the
 *  same family. Both are opaque, so the pill reads the same anywhere it lands. */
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
}: {
  value: string;
  kind?: "availability" | "liveness" | "plain";
  tone?: Tone;
  title?: string;
}) {
  const resolved =
    tone ??
    (kind === "liveness" ? LIVENESS_TONE[value] : AVAILABILITY_TONE[value]) ??
    "neutral";
  return (
    <span
      title={title}
      className={cx(
        "inline-flex items-center whitespace-nowrap rounded px-1.5 py-[3px] text-[11px] font-semibold leading-none",
        TONES[resolved],
      )}
    >
      {value.replace(/_/g, " ")}
    </span>
  );
}

/** A count badge for tabs and sidebar items. */
export function Count({ value, tone = "neutral" }: { value: number; tone?: Tone }) {
  return (
    <span
      className={cx(
        "ml-auto inline-flex h-[18px] min-w-[18px] items-center justify-center rounded px-1 text-[10px] font-bold tabular-nums",
        TONES[tone],
      )}
    >
      {value}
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
      className="font-mono text-[12.5px] tabular-nums text-ink hover:text-accent"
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
 * Windows does not ship them. A regional-indicator pair that the font cannot compose
 * falls back to two letter tiles, so `🇸🇾 SY` reads as "SY SY" — the decoration turns into
 * duplicated noise in every table. Measuring settles it: a composed flag is one glyph and
 * narrower than the two letters it is made of.
 *
 * Computed once, lazily, and cached.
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

/** A flag, where the machine can draw one. Nothing at all where it cannot — the ISO code
 *  beside it already carries the information. */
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

/** Age in seconds, coloured by how stale it is. Used for price freshness (B29). */
export function Age({ seconds, warnAfter = 3600, badAfter = 21600 }: {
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
        "flex flex-col items-center justify-center gap-2 px-6 text-center",
        compact ? "py-8" : "py-16",
      )}
    >
      {icon && <span className="text-faint">{icon}</span>}
      <p className="text-[13px] font-medium text-ink">{title}</p>
      {hint && <p className="max-w-md text-[12px] leading-relaxed text-muted">{hint}</p>}
      {action && <div className="mt-1">{action}</div>}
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
    <div className="m-2 rounded-[8px] border border-line bg-bad-soft p-4">
      <div className="flex items-start gap-2.5">
        <span className="mt-0.5 shrink-0 text-bad">
          <Alert size={15} />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-[13px] font-medium text-bad">
            {problem?.detail ?? (error as Error)?.message ?? "Something went wrong."}
          </p>
          {(problem?.code || problem?.correlation_id) && (
            <p className="mt-1 font-mono text-[11px] text-bad">
              {problem?.code}
              {problem?.correlation_id ? ` · ${problem.correlation_id}` : ""}
            </p>
          )}
          {onRetry && (
            <Button variant="default" className="mt-3" onClick={onRetry}>
              <Refresh size={13} />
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
    <div className="space-y-2.5 py-1">
      {Array.from({ length: lines }).map((_, index) => (
        <div key={index} className={cx("h-3 rounded shimmer", widths[index % widths.length])} />
      ))}
    </div>
  );
}

export function SkeletonRows({ rows = 10, cols = 5 }: { rows?: number; cols?: number }) {
  const widths = ["w-28", "w-12", "w-20", "w-16", "w-24", "w-14"];
  return (
    <div>
      {Array.from({ length: rows }).map((_, row) => (
        <div key={row} className="flex h-[34px] items-center gap-4 border-b border-line px-3">
          {Array.from({ length: cols }).map((_, col) => (
            <div key={col} className={cx("h-3 rounded shimmer", widths[col % widths.length])} />
          ))}
        </div>
      ))}
    </div>
  );
}

export function SkeletonTiles({ count = 4 }: { count?: number }) {
  return (
    <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
      {Array.from({ length: count }).map((_, index) => (
        <div key={index} className="panel px-4 py-3">
          <div className="h-2.5 w-16 rounded shimmer" />
          <div className="mt-2.5 h-7 w-20 rounded shimmer" />
          <div className="mt-2 h-2.5 w-24 rounded shimmer" />
        </div>
      ))}
    </div>
  );
}

export function SkeletonChart({ height = 180 }: { height?: number }) {
  const bars = [45, 70, 35, 85, 60, 95, 50, 75, 40, 65, 80, 55];
  return (
    <div className="flex items-end gap-2" style={{ height }}>
      {bars.map((value, index) => (
        <div key={index} className="flex-1 rounded-t shimmer" style={{ height: `${value}%` }} />
      ))}
    </div>
  );
}

/** A blocking spinner for a region with no meaningful skeleton shape. */
export function Loading({ label = "Loading", pad = 10 }: { label?: string; pad?: number }) {
  return (
    <div
      className="flex items-center justify-center gap-2 text-[12px] text-muted"
      style={{ padding: `${pad * 4}px 0` }}
    >
      <Spinner size={14} />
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

export function Button({
  variant = "default",
  className,
  loading,
  children,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: keyof typeof BUTTON_VARIANTS;
  loading?: boolean;
}) {
  return (
    <button
      {...props}
      disabled={props.disabled || loading}
      className={cx(
        "inline-flex h-[30px] items-center justify-center gap-1.5 rounded-[6px] px-2.5 text-[12.5px] font-medium transition-colors",
        "disabled:cursor-not-allowed disabled:opacity-50",
        BUTTON_VARIANTS[variant],
        className,
      )}
    >
      {loading && <Spinner size={13} />}
      {children}
    </button>
  );
}

export function IconButton({
  label,
  className,
  active,
  children,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & { label: string; active?: boolean }) {
  return (
    <button
      {...props}
      title={label}
      aria-label={label}
      className={cx(
        "inline-flex h-[30px] w-[30px] items-center justify-center rounded-[6px] transition-colors",
        active ? "bg-accent-soft text-accent" : "text-muted hover:bg-sunken hover:text-ink",
        "disabled:cursor-not-allowed disabled:opacity-50",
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
      <span className="mb-1 block text-[11px] font-semibold uppercase tracking-[0.04em] text-faint">
        {label}
      </span>
      {children}
      {error ? (
        <span className="mt-1 block text-[11.5px] text-bad">{error}</span>
      ) : (
        hint && <span className="mt-1 block text-[11.5px] leading-snug text-muted">{hint}</span>
      )}
    </label>
  );
}

export const inputClass =
  "h-[30px] w-full rounded-[6px] border border-line-strong bg-surface px-2 text-[13px] text-ink " +
  "placeholder:text-faint outline-none focus:border-accent";

export const selectClass = cx(inputClass, "cursor-pointer pr-7");

export function SearchInput({
  value,
  onChange,
  placeholder = "Search",
  className,
}: {
  value: string;
  onChange: (next: string) => void;
  placeholder?: string;
  className?: string;
}) {
  return (
    <div className={cx("relative", className)}>
      <SearchIcon
        size={13}
        className="pointer-events-none absolute left-2 top-1/2 -translate-y-1/2 text-faint"
      />
      <input
        value={value}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
        className={cx(inputClass, "pl-7", value && "pr-7")}
      />
      {value && (
        <button
          type="button"
          onClick={() => onChange("")}
          aria-label="Clear"
          className="absolute right-1.5 top-1/2 -translate-y-1/2 rounded p-0.5 text-faint hover:text-ink"
        >
          <X size={12} />
        </button>
      )}
    </div>
  );
}

/** Mutually exclusive choices, shown all at once. Better than a dropdown when there are
 *  five or fewer and the operator switches often. */
export function Segmented<T extends string>({
  options,
  value,
  onChange,
  size = "md",
}: {
  options: { value: T; label: ReactNode; title?: string }[];
  value: T;
  onChange: (next: T) => void;
  size?: "sm" | "md";
}) {
  return (
    <div className="inline-flex rounded-[6px] border border-line-strong bg-sunken p-[2px]">
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          title={option.title}
          onClick={() => onChange(option.value)}
          aria-pressed={value === option.value}
          className={cx(
            "inline-flex items-center gap-1.5 rounded-[4px] font-medium transition-colors",
            size === "sm" ? "h-[22px] px-2 text-[11.5px]" : "h-[24px] px-2.5 text-[12px]",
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
        "relative inline-flex h-[18px] w-[32px] shrink-0 items-center rounded-full transition-colors",
        checked ? "bg-accent" : "bg-line-strong",
        disabled && "cursor-not-allowed opacity-50",
      )}
    >
      <span
        className={cx(
          "inline-block h-[14px] w-[14px] rounded-full bg-white transition-transform",
          checked ? "translate-x-[16px]" : "translate-x-[2px]",
        )}
      />
    </button>
  );
}

/* ===================================================================== dialogs */

export function Modal({
  title,
  subtitle,
  onClose,
  children,
  footer,
  width = "md",
  icon,
}: {
  title: string;
  subtitle?: ReactNode;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  width?: "sm" | "md" | "lg" | "xl";
  icon?: ReactNode;
}) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const max = { sm: "max-w-sm", md: "max-w-lg", lg: "max-w-2xl", xl: "max-w-4xl" }[width];

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      style={{ background: "rgba(9, 11, 15, 0.55)" }}
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onClick={(event) => event.stopPropagation()}
        className={cx(
          "flex max-h-[86vh] w-full flex-col rounded-[12px] border border-line bg-surface shadow-2xl",
          max,
        )}
      >
        <div className="flex shrink-0 items-start justify-between gap-4 border-b border-line px-5 py-3.5">
          <div className="flex min-w-0 items-start gap-2.5">
            {icon && <span className="mt-0.5 shrink-0 text-accent">{icon}</span>}
            <div className="min-w-0">
              <h2 className="text-[14px] font-semibold leading-tight text-ink">{title}</h2>
              {subtitle && (
                <p className="mt-1 text-[12px] leading-snug text-muted">{subtitle}</p>
              )}
            </div>
          </div>
          <IconButton label="Close" onClick={onClose} className="-mr-1.5 -mt-1">
            <X size={15} />
          </IconButton>
        </div>

        <div className="min-h-0 flex-1 overflow-auto px-5 py-4">{children}</div>

        {footer && (
          <div className="flex shrink-0 items-center justify-end gap-2 border-t border-line bg-sunken px-5 py-3">
            {footer}
          </div>
        )}
      </div>
    </div>
  );
}

export function Drawer({
  title,
  onClose,
  children,
  footer,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
}) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-40 flex justify-end"
      style={{ background: "rgba(9, 11, 15, 0.45)" }}
      onClick={onClose}
    >
      <aside
        onClick={(event) => event.stopPropagation()}
        className="flex h-full w-full max-w-xl flex-col border-l border-line bg-surface shadow-2xl"
      >
        <div className="flex shrink-0 items-center justify-between border-b border-line px-5 py-3.5">
          <h2 className="truncate font-mono text-[13px] font-semibold text-ink">{title}</h2>
          <IconButton label="Close" onClick={onClose} className="-mr-1.5">
            <X size={15} />
          </IconButton>
        </div>
        <div className="min-h-0 flex-1 overflow-auto p-5">{children}</div>
        {footer && (
          <div className="flex shrink-0 items-center justify-end gap-2 border-t border-line bg-sunken px-5 py-3">
            {footer}
          </div>
        )}
      </aside>
    </div>
  );
}

/* ====================================================================== format */

/** Integer cents, formatted. The API never sends a float and neither does this. */
export function money(cents: number | null | undefined, currency = "USD"): string {
  if (cents === null || cents === undefined) return "—";
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(cents);
  const symbol = currency === "USD" ? "$" : `${currency} `;
  return `${sign}${symbol}${Math.floor(abs / 100)}.${String(abs % 100).padStart(2, "0")}`;
}

/** A definition row — label left, value right. Used in drawers and detail panels. */
export function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-line py-1.5 last:border-0">
      <span className="shrink-0 truncate text-[12px] text-muted">{label}</span>
      <span className="min-w-0 truncate text-right text-[12.5px] text-ink">{children}</span>
    </div>
  );
}
