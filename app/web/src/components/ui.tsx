/**
 * The shared vocabulary: layout, panels, controls, dialogs, cells.
 *
 * Everything visual is decided here once. A page composes these and sets no colours,
 * paddings or font sizes of its own — that is the only way ten screens stay looking like
 * one program.
 *
 * The scale, so it stops being re-invented per screen:
 *
 *   page gutter     16px (px-4)        gap between panels   12px (gap-3)
 *   topbar          56px               panel header         38px
 *   control height  30px (md)          table row            36px / 30px compact
 *   page title      13px semibold      panel title          13px semibold  (text-base)
 *   body            13px (text-base)   meta                 11px (text-xs), sentence case
 *
 * Type is set on the named scale in `styles.css` — `text-2xs` 10px through `text-5xl` 40px —
 * and never by hand. This header said the page title was 15px for a long time after it was
 * 13.5px; a scale with names is the only kind that stays true.
 *
 * Colours are flat tokens from `styles.css`. No alpha, no gradients.
 */

import type { ReactElement, ReactNode } from "react";
import {
  cloneElement,
  createContext,
  isValidElement,
  useCallback,
  useContext,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";

import { countryName, isoLabel } from "./countries";
import { cx } from "./cx";
import { Flag } from "./flag";
import * as Icon from "./icons";
import { ICON } from "./icons";
import { Tooltip } from "./tooltip";

export { cx };

/* ======================================================================== page */

/** Full-height column: a fixed header, one scrolling region, an optional fixed footer.
 *  The window itself never scrolls — that difference is most of what makes this feel like
 *  an application rather than a document. */
export function Page({ children }: { children: ReactNode }) {
  return <div className="flex h-full min-h-0 flex-col select-none">{children}</div>;
}

/** What the shell wants drawn at the right-hand end of every page header: help, the
 *  bell, the theme, the lock. Provided once by the shell; every page inherits it. */
/**
 * The chrome every page header carries, in two clusters.
 *
 * `lead` sits on the left, beside the page's own title: search belongs there because it is
 * how you *leave* this page, and reading order puts it before the page's actions rather
 * than after them. `trail` sits on the right with the state of the machine — safe mode,
 * help, the bell — which is what you glance at, not what you reach for.
 */
export type HeaderTools = {
  lead?: ReactNode;
  trail?: ReactNode;
  mobileNav?: {
    open: boolean;
    toggle: () => void;
    close: () => void;
  };
};

export const HeaderToolsContext = createContext<HeaderTools>({});

/**
 * The topbar: the bar across the top of every screen.
 *
 * Left: what this screen is. Middle-right: what you can do to it. Far right: the tools
 * that follow you everywhere. One band, the same height as the sidebar's brand block,
 * so the two form one continuous line rather than two rectangles that nearly line up.
 */
export function PageHeader({
  title,
  subtitle,
  lead,
  actions,
  tools,
  tourId,
}: {
  title?: ReactNode;
  /** Only the connected-account page uses this now, for a breadcrumb. It is deliberately not
   *  a place for a summary line: eight of those read as second titles and were removed on
   *  2026-09-02 (§1.4). */
  subtitle?: ReactNode;
  /** The page's own left-hand content, beside its title.
   *
   *  Reserved for state you must be able to reach *from anywhere on the page* rather than an
   *  action you perform on it — Inventory puts the live-runs button here. Actions belong in
   *  `actions`, on the right, where every other page keeps them. */
  lead?: ReactNode;
  actions?: ReactNode;
  tools?: ReactNode;
  tourId?: string;
}) {
  const global = useContext(HeaderToolsContext);
  return (
    <header className="shrink-0 border-b border-line bg-surface select-none" data-tour={tourId}>
      <div className="flex min-h-[50px] sm:min-h-[52px] flex-wrap items-center justify-between gap-2 px-3 sm:px-4 py-1.5">
        <div className="flex min-w-0 flex-1 items-center gap-2 sm:gap-3">
          {global.mobileNav && (
            <button
              type="button"
              onClick={global.mobileNav.toggle}
              className="press inline-flex h-[30px] w-[30px] shrink-0 items-center justify-center rounded-[6px] text-muted hover:bg-sunken hover:text-ink md:hidden"
              aria-label="Toggle navigation menu"
            >
              <Icon.Menu size={18} {...ICON} />
            </button>
          )}
          {typeof title === "string" ? (
            <h1 className="shrink-0 text-sm sm:text-base font-semibold tracking-[-0.01em] text-ink">
              {title}
            </h1>
          ) : (
            title
          )}
          {subtitle && (
            <div className="min-w-0">
              <p className="truncate text-xs sm:text-base leading-tight text-muted">{subtitle}</p>
            </div>
          )}
          {lead}
          {global.lead}
        </div>
        <div className="flex shrink-0 items-center gap-1 sm:gap-1.5 flex-wrap justify-end">
          {actions}
          {global.trail && (
            <>
              {actions && <span className="mx-1 sm:mx-1.5 h-4 sm:h-5 w-px bg-line" />}
              {global.trail}
            </>
          )}
        </div>
      </div>
      {tools && (
        <div className="flex flex-wrap items-center gap-1.5 border-t border-line bg-sunken/80 px-3 sm:px-4 py-1.5 overflow-x-auto scroll-x">
          {tools}
        </div>
      )}
    </header>
  );
}

/** A scrolling region. Use when content genuinely grows; prefer `PageFill`. */
export function PageBody({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cx("scroll-area min-h-0 flex-1 bg-app", className)}>{children}</div>
  );
}

/** A region that fills the window exactly. Whatever is inside scrolls, not the page.
 *  Default flush: true to eliminate dead margin/padding gaps with the sidebar and topbar,
 *  providing a unified edge-to-edge desktop application surface. */
export function PageFill({
  children,
  className,
  flush = true,
}: {
  children: ReactNode;
  className?: string;
  /** Drop the gutter and let the content meet the frame (defaults to true for desktop app docking). */
  flush?: boolean;
}) {
  return (
    <div
      className={cx(
        "min-h-0 flex-1 overflow-y-auto overflow-x-hidden bg-app",
        flush ? "p-0" : "p-2 sm:p-3 md:p-3.5",
        className,
      )}
    >
      {children}
    </div>
  );
}

/** The status strip at the bottom of the window. Always visible, never scrolls. */
export function Footer({ left, right }: { left?: ReactNode; right?: ReactNode }) {
  return (
    <footer className="flex h-[26px] shrink-0 items-center justify-between gap-4 border-t border-line bg-surface px-3 sm:px-4 text-xs text-muted select-none">
      <div className="flex min-w-0 flex-1 items-center gap-3 overflow-hidden whitespace-nowrap">
        {left}
      </div>
      <div className="flex shrink-0 items-center gap-3 whitespace-nowrap">{right}</div>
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
  tourId,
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
  /** An entrance, asked for (§254). A panel is drawn still: every panel of every page rose on
   *  every visit, which is motion by default, not motion that means anything. A screen that has
   *  one moment worth staging may stage it; the number staggers a row of them. No screen does. */
  rise?: 1 | 2 | 3 | 4;
  /** Anchor for the site tour. */
  tourId?: string;
}) {
  return (
    <section
      data-tour={tourId}
      className={cx(
        // `min-w-0` matters inside a grid: a child's default `min-width: auto` lets one long
        // unbreakable line push the column past the viewport, and the page then scrolls
        // sideways. Panels never want that.
        "panel flex min-w-0 flex-col overflow-hidden",
        fill && "h-full min-h-0",
        rise && `rise rise-${rise}`,
        className,
      )}
    >
      {(title || actions) && (
        <div className="flex min-h-[38px] shrink-0 items-center justify-between gap-2 sm:gap-3 border-b border-line px-2.5 sm:px-3 py-1 flex-wrap">
          <div className="flex min-w-0 items-center gap-1.5 sm:gap-2">
            {icon && <span className="shrink-0 text-faint">{icon}</span>}
            {/* The heading gives way *last*.
                Both this and the hint are `truncate`, so both shrink — and flexbox shares
                the deficit in proportion to width, which means the long hint took most of
                it and the short title still lost half of itself. The Prices page read
                "Price ..." and "Wh...". A near-zero shrink factor says: compress the hint
                to nothing first, and only then start on the name of the panel. It is a
                ratio, not an amount — a title with no hint beside it is still the only
                thing that can give, so it still truncates rather than overflowing. */}
            {title && (
              <Tooltip tip={typeof title === "string" ? title : undefined} whenClipped>
                <h2 className="shrink-[0.001] truncate text-sm sm:text-base font-semibold text-ink">{title}</h2>
              </Tooltip>
            )}
            {state.busy && !state.loading && (
              <Icon.Spinner
                size={11}
                {...ICON}
                className="shrink-0 animate-spin text-faint"
                aria-label="Refreshing"
              />
            )}
            {hint && (
              <Tooltip tip={typeof hint === "string" ? hint : undefined} whenClipped>
                <span className="min-w-0 truncate text-xs text-faint">{hint}</span>
              </Tooltip>
            )}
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
        <div className="shrink-0 border-t border-line bg-sunken px-3 py-1.5 text-xs text-muted">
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
    4: "grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 2xl:grid-cols-4",
    5: "grid-cols-1 min-[520px]:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5 2xl:grid-cols-5",
    6: "grid-cols-1 min-[520px]:grid-cols-2 sm:grid-cols-3 xl:grid-cols-6",
  } as const;
  return <div className={cx("grid gap-2 sm:gap-2.5", map[cols], className)}>{children}</div>;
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
/** Where an arrow key goes in a row of `count` things from `index`: ← → (and ↑ ↓ in a vertical
 *  row) step and wrap, Home and End jump to the ends. `null` for any other key. */
function arrowTo(key: string, index: number, count: number, direction: "horizontal" | "both"): number | null {
  const back = key === "ArrowLeft" || (direction === "both" && key === "ArrowUp");
  const on = key === "ArrowRight" || (direction === "both" && key === "ArrowDown");
  if (on) return (index + 1) % count;
  if (back) return (index - 1 + count) % count;
  if (key === "Home") return 0;
  if (key === "End") return count - 1;
  return null;
}

/** A row of tabs (§252): a `tablist` of `tab`s, one tab stop for the row, ← → Home End to move
 *  between them, and the tab the arrows land on is the one shown. */
export function Tabs<T extends string>({
  tabs,
  value,
  onChange,
  right,
  label,
}: {
  tabs: { value: T; label: string; icon?: ReactNode; count?: number }[];
  value: T;
  onChange: (next: T) => void;
  right?: ReactNode;
  /** What the tabs choose between, when the page does not already say it. */
  label?: string;
}) {
  const buttons = useRef(new Map<T, HTMLButtonElement>());
  const current = tabs.some((tab) => tab.value === value) ? value : tabs[0]?.value;
  const onKey = (event: React.KeyboardEvent, index: number) => {
    const next = arrowTo(event.key, index, tabs.length, "horizontal");
    if (next === null) return;
    event.preventDefault();
    const tab = tabs[next];
    onChange(tab.value);
    buttons.current.get(tab.value)?.focus();
  };
  return (
    <div className="flex shrink-0 items-center justify-between gap-3 border-b border-line">
      <div role="tablist" aria-label={label} className="flex min-w-0 items-center gap-0.5 overflow-x-auto scroll-x px-1">
        {tabs.map((tab, index) => {
          const active = tab.value === value;
          return (
            <button
              key={tab.value}
              ref={(node) => {
                if (node) buttons.current.set(tab.value, node);
                else buttons.current.delete(tab.value);
              }}
              type="button"
              role="tab"
              aria-selected={active}
              tabIndex={tab.value === current ? 0 : -1}
              onClick={() => onChange(tab.value)}
              onKeyDown={(event) => onKey(event, index)}
              className={cx(
                "press relative flex h-[36px] shrink-0 items-center gap-1.5 whitespace-nowrap px-2.5 text-base font-medium",
                active ? "text-ink" : "text-muted hover:text-ink",
              )}
            >
              <span className={active ? "text-accent" : "text-faint"}>{tab.icon}</span>
              {tab.label}
              {tab.count !== undefined && tab.count > 0 && (
                <span
                  className={cx(
                    "rounded-full px-1.5 text-xs font-semibold tabular-nums",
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
  breakdown,
  tourId,
  active,
  hint,
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  icon?: ReactNode;
  tone?: "neutral" | "good" | "warn" | "bad" | "accent";
  loading?: boolean;
  onClick?: () => void;
  /** The tile is the control for what is showing below it, and this is the one showing. Drawn
   *  as pressed, and said as pressed. Only means something with `onClick`. */
  active?: boolean;
  /** What pressing the tile does, for the hover and for a screen reader. */
  hint?: string;
  /** A sparkline or similar, drawn along the bottom. */
  chart?: ReactNode;
  /** Signed change against the previous period — a percentage, unless `text` says it another
   *  way (a difference in sales or in money reads better than +633% over a quiet week). */
  delta?: { value: number; label: string; text?: string } | null;
  /** Two or three lines under the number, saying what it is made of. A headline with no
   *  composition is a number you have to go somewhere else to understand. */
  breakdown?: { label: string; value: ReactNode; tone?: "good" | "warn" | "bad" }[];
  tourId?: string;
}) {
  const toneText = {
    neutral: "text-ink",
    good: "text-good",
    warn: "text-warn",
    bad: "text-bad",
    accent: "text-accent",
  }[tone];

  /* A tile is a ledger entry: the caption is a column heading — the mono, upper case,
     letterspaced — and the figure under it is set in the mono at display size, because
     the figure is the whole point of the tile. The icon sits plain in the tone's ink;
     it used to be boxed in a tinted square, which is a button that does nothing. */
  const body = (
    <>
      <div className="flex items-start justify-between gap-2">
        <span className="truncate pt-0.5 font-mono text-xs font-medium uppercase tracking-[0.08em] text-muted">
          {label}
        </span>
        {icon && (
          <span className={cx("shrink-0 pt-px", tone === "neutral" ? "text-faint" : toneText)}>
            {icon}
          </span>
        )}
      </div>

      {loading ? (
        <div className="mt-2 h-6 w-20 rounded shimmer" />
      ) : (
        <div className="mt-1.5 flex items-baseline gap-1.5">
          <p className={cx("font-mono text-2xl sm:text-3xl font-medium leading-none tabular-nums", toneText)}>
            {value}
          </p>
          {delta && delta.value !== 0 && (
            // A tab stop of its own only where the tile is not a button: a focusable thing
            // inside a button is invalid HTML and a second stop for the same tile, and there
            // the tile's own tip carries the comparison instead (below, §271).
            <Tooltip tip={delta.label} focusable={!onClick}>
              <span
                className={cx(
                  "flex items-center gap-0.5 text-xs font-semibold",
                  delta.value > 0 ? "text-good" : "text-bad",
                )}
              >
                {delta.value > 0 ? (
                  <Icon.Up size={11} {...ICON} />
                ) : (
                  <Icon.Down size={11} {...ICON} />
                )}
                {delta.text ?? `${Math.abs(delta.value)}%`}
              </span>
            </Tooltip>
          )}
        </div>
      )}

      {sub && !loading && (
        <p className="mt-1 line-clamp-2 text-xs leading-snug text-muted">{sub}</p>
      )}

      {breakdown && !loading && breakdown.length > 0 && (
        <ul className="mt-2 space-y-[2px]">
          {breakdown.map((line) => (
            <li
              key={line.label}
              className="flex items-baseline justify-between gap-2 text-xs"
            >
              <span className="truncate text-faint">{line.label}</span>
              <span
                className={cx(
                  "shrink-0 font-mono font-medium tabular-nums",
                  line.tone === "good"
                    ? "text-good"
                    : line.tone === "warn"
                      ? "text-warn"
                      : line.tone === "bad"
                        ? "text-bad"
                        : "text-muted",
                )}
              >
                {line.value}
              </span>
            </li>
          ))}
        </ul>
      )}
      {chart && !loading && <div className="mt-2">{chart}</div>}
    </>
  );

  /* `flex flex-col`, so the content starts at the top.
     A row of tiles is read down its captions and across its figures, and that only works
     if they share a line. These are `<button>`s, and a button centres its content
     vertically however its display is set — so the two tiles carrying one sub-line sat
     twenty pixels below the three carrying a breakdown, and the five figures in the
     Dashboard's headline row were on three different baselines. An explicit flex column
     is the one display in which a button lays its children out normally. */
  const base = "panel flex flex-col p-2.5 sm:px-3.5 sm:py-3 text-left";
  if (onClick) {
    const button = (
      <button
        type="button"
        onClick={onClick}
        data-tour={tourId}
        aria-pressed={active === undefined ? undefined : active}
        className={cx(
          base,
          "press",
          active
            ? "border-accent-line bg-accent-soft/40 shadow-[inset_0_-2px_0_var(--c-accent)]"
            : "hover:border-line-strong hover:bg-sunken",
        )}
      >
        {body}
      </button>
    );
    /* One tip for the one control: the comparison first, then what pressing it does. The tile's
       hint used to be the only tip on the button while the ▲/▼ chip inside kept its own, and
       focusing the chip opened the hint over it — so the keyboard could never read the
       comparison at all (§271). */
    const tip = [delta && delta.value !== 0 ? delta.label : null, hint].filter(Boolean).join("\n");
    return tip ? <Tooltip tip={tip}>{button}</Tooltip> : button;
  }
  return (
    <div className={base} data-tour={tourId}>
      {body}
    </div>
  );
}

/* ==================================================================== banners */

/**
 * A strip across the top of the window for a condition that affects everything.
 *
 * Reserved for state that changes what every other screen means — safe mode off, the worker
 * stopped. A banner for a per-screen problem trains people to close banners.
 */
export function Banner({
  tone = "warn",
  icon,
  children,
  action,
  onDismiss,
}: {
  tone?: "warn" | "bad" | "info";
  icon?: ReactNode;
  children: ReactNode;
  action?: ReactNode;
  onDismiss?: () => void;
}) {
  const styles = {
    warn: "bg-warn-soft text-warn",
    bad: "bg-bad-soft text-bad",
    info: "bg-accent-soft text-accent",
  }[tone];

  return (
    <div
      className={cx(
        "flex min-h-[30px] shrink-0 items-center gap-2 border-b border-line px-3 sm:px-4 py-1 text-xs sm:text-sm flex-wrap",
        styles,
      )}
      role="status"
    >
      {icon && <span className="shrink-0">{icon}</span>}
      <span className="min-w-0 flex-1 font-medium">{children}</span>
      {action && <div className="shrink-0 flex items-center gap-1.5">{action}</div>}
      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss"
          className="press shrink-0 rounded p-0.5 opacity-70 hover:opacity-100"
        >
          <Icon.X size={12} {...ICON} />
        </button>
      )}
    </div>
  );
}

/**
 * An inline note inside a panel or dialog. One tone, one icon, one sentence or two.
 *
 * Every screen was drawing its own `flex gap-1.5 rounded bg-x-soft` box; this is that box,
 * once, so an amber note on Imports is the same amber note as on Sell.
 */
export function Callout({
  tone = "info",
  icon,
  title,
  children,
  className,
  compact,
  action,
}: {
  tone?: "info" | "good" | "warn" | "bad" | "neutral";
  icon?: ReactNode;
  title?: ReactNode;
  children?: ReactNode;
  className?: string;
  compact?: boolean;
  action?: ReactNode;
}) {
  const styles = {
    info: "bg-accent-soft text-accent",
    good: "bg-good-soft text-good",
    warn: "bg-warn-soft text-warn",
    bad: "bg-bad-soft text-bad",
    neutral: "bg-sunken text-muted",
  }[tone];
  const glyph =
    icon ??
    (tone === "good" ? (
      <Icon.Ok size={14} {...ICON} />
    ) : tone === "warn" || tone === "bad" ? (
      <Icon.Alert size={14} {...ICON} />
    ) : (
      <Icon.Info size={14} {...ICON} />
    ));
  return (
    <div
      className={cx(
        "flex items-start gap-2.5 rounded-[7px]",
        compact ? "px-2.5 py-2 text-sm" : "px-3 py-2.5 text-sm",
        styles,
        className,
      )}
    >
      <span className="mt-px shrink-0">{glyph}</span>
      <div className="min-w-0 flex-1 leading-relaxed">
        {title && <p className="font-semibold">{title}</p>}
        {children && <div className={cx(title ? "mt-0.5" : undefined, "break-words")}>{children}</div>}
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  );
}

/* ================================================================ filter chips */

export type FilterChip = { key: string; label: string; value: string; onRemove: () => void };

/**
 * The filters currently applied, each removable on its own.
 *
 * A row of checkboxes says what you *could* filter by; a row of chips says what you *are*
 * filtering by, which is the question someone staring at an unexpected row count is
 * actually asking.
 */
export function FilterChips({
  chips,
  onClear,
  children,
}: {
  chips: FilterChip[];
  onClear?: () => void;
  /** The "add a filter" control, drawn after the chips. */
  children?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {chips.map((chip) => (
        <span
          key={chip.key}
          className="inline-flex h-[26px] items-center gap-1 rounded-full border border-accent-line bg-accent-soft pl-2.5 pr-1 text-sm text-accent"
        >
          {chip.label && <span>{chip.label}</span>}
          <span className="font-semibold">{chip.value}</span>
          <button
            type="button"
            onClick={chip.onRemove}
            aria-label={`Remove the ${chip.label || chip.value} filter`}
            className="press rounded-full p-0.5 opacity-70 hover:bg-accent-line hover:opacity-100"
          >
            <Icon.X size={11} {...ICON} />
          </button>
        </span>
      ))}
      {children}
      {chips.length > 1 && onClear && (
        <button
          type="button"
          onClick={onClear}
          className="press inline-flex h-[26px] items-center gap-1 rounded-full px-2 text-sm text-muted hover:text-bad"
        >
          <Icon.X size={11} {...ICON} />
          Clear all
        </button>
      )}
    </div>
  );
}

/* =============================================================== identity cell */

/**
 * A two-line cell: what the row *is* on top, what identifies it underneath, with a status
 * mark on the left.
 */
export function IdentityCell({
  mark,
  tone = "neutral",
  primary,
  secondary,
}: {
  /** One or two characters, or a small icon. */
  mark?: ReactNode;
  tone?: Tone;
  primary: ReactNode;
  secondary?: ReactNode;
}) {
  return (
    <span className="flex items-center gap-2.5">
      {mark !== undefined && (
        <span
          className={cx(
            "flex h-[26px] w-[26px] shrink-0 items-center justify-center rounded-[6px] font-mono text-2xs font-semibold uppercase",
            TONES[tone],
          )}
        >
          {mark}
        </span>
      )}
      <span className="min-w-0">
        <span className="block truncate leading-tight text-ink">{primary}</span>
        {secondary && (
          <span className="block truncate text-xs leading-tight text-faint">{secondary}</span>
        )}
      </span>
    </span>
  );
}

/** Write to the clipboard and say so for a moment. */
export function useCopy(timeout = 1400) {
  const [copied, setCopied] = useState(false);
  const copy = (value: string) => {
    navigator.clipboard?.writeText(value).then(
      () => {
        setCopied(true);
        setTimeout(() => setCopied(false), timeout);
      },
      () => undefined,
    );
  };
  return { copied, copy };
}

/** A small copy control that confirms itself. */
export function CopyButton({
  value,
  label = "Copy",
  size = "sm",
  className,
  children,
}: {
  value: string;
  label?: string;
  size?: "sm" | "md";
  className?: string;
  children?: ReactNode;
}) {
  const { copied, copy } = useCopy();
  if (children) {
    return (
      <Button
        size={size}
        variant={copied ? "soft" : "default"}
        className={className}
        onClick={(event) => {
          event.stopPropagation();
          copy(value);
        }}
      >
        {copied ? <Icon.CopyCheck size={12} {...ICON} /> : <Icon.Copy size={12} {...ICON} />}
        {copied ? "Copied" : children}
      </Button>
    );
  }
  return (
    <IconButton
      size={size}
      label={copied ? "Copied" : label}
      className={cx(copied && "text-good", className)}
      onClick={(event) => {
        event.stopPropagation();
        copy(value);
      }}
    >
      {copied ? (
        <Icon.Check size={size === "sm" ? 12 : 14} {...ICON} className="text-good" />
      ) : (
        <Icon.Copy size={size === "sm" ? 12 : 14} {...ICON} />
      )}
    </IconButton>
  );
}

/** A value with a copy button that confirms itself, and stays out of the way until hovered. */
export function CopyValue({ value, mono = true }: { value: string; mono?: boolean }) {
  const { copied, copy } = useCopy();
  return (
    <span className="group inline-flex min-w-0 items-center gap-1">
      <span className={cx("truncate", mono && "font-mono text-sm")}>{value}</span>
      <button
        type="button"
        aria-label="Copy"
        onClick={(event) => {
          event.stopPropagation();
          copy(value);
        }}
        className={cx(
          // Out of sight until the value is hovered — or the button itself has the keyboard's
          // focus, or the screen has no hover at all (§252).
          "press shrink-0 rounded p-0.5 text-faint hover:text-ink group-hover:opacity-100",
          "focus-visible:opacity-100 pointer-coarse:opacity-100",
          copied ? "opacity-100" : "opacity-0",
        )}
      >
        {copied ? (
          <Icon.Check size={11} {...ICON} className="text-good" />
        ) : (
          <Icon.Copy size={11} {...ICON} />
        )}
      </button>
    </span>
  );
}

/* ======================================================================= pills */

/** Status colour is a *pair*: a flat soft background and a strong foreground from the same
 *  family. Both opaque, so the pill reads the same wherever it lands. */
const TONES = {
  good: "bg-good-soft text-good ring-1 ring-good/20 shadow-2xs",
  warn: "bg-warn-soft text-warn ring-1 ring-warn/25 shadow-2xs",
  bad: "bg-bad-soft text-bad ring-1 ring-bad/20 shadow-2xs",
  info: "bg-info-soft text-info ring-1 ring-info/20 shadow-2xs",
  accent: "bg-accent-soft text-accent ring-1 ring-accent/20 shadow-2xs",
  neutral: "bg-neutral-soft text-neutral ring-1 ring-neutral/20 shadow-2xs",
} as const;

export type Tone = keyof typeof TONES;

export const AVAILABILITY_TONE: Record<string, Tone> = {
  sellable: "good",
  unverified: "neutral",
  held: "warn",
  locked_2fa: "warn",
  offered: "accent",
  sold: "info",
  quarantined: "bad",
  // The fates a set-aside account can carry. They are dispositions, not availabilities, but a
  // Pill drawn from one shares this map: frozen reads as recoverable (warn — TG-Lion's 7-day
  // recovery), banned/dead as terminal (bad), deleted as gone (neutral), a duplicate as a
  // number that is fine and already had (neutral), and *waiting* as the other half of the
  // 2FA Waiting tab (warn, like `locked_2fa`) — it had no entry and stamped grey under an amber
  // tab. Inventory's tab counts read this same map, so a count and the stamps it counts can
  // no longer disagree (§271).
  frozen: "warn",
  banned: "bad",
  dead: "bad",
  deleted: "neutral",
  duplicate: "neutral",
  waiting: "warn",
};

/** What a state is called on screen, where the wire name would be misread.
 *
 *  `quarantined` is the one case. It is an *availability* — an account the operator set
 *  aside by hand — and it shares its name with `quarantine_items`, the table of files held
 *  back from an import. Since **D41** those are genuinely different sets: an account
 *  Telegram refused has no row at all and lives only in that table, so a tab reading
 *  "Quarantined" on Inventory and another on Imports meant two different things. The wire
 *  value is unchanged; only the word a person reads is. */
/**
 * What an availability state is *called*, everywhere it is shown.
 *
 * The enum is the database's word; these are the operator's. Only `quarantined` was
 * mapped, and only the stamp read the map — so the Dashboard's donut, which prints the
 * raw key, called the same two accounts "Quarantined" while Inventory stamped them
 * `SET ASIDE` and the Imports page used the word "quarantine" for unreadable *files*,
 * which are not accounts at all. `locked_2fa` had the same split: "Locked 2fa" on the
 * donut against the "2FA" tab beside it.
 *
 * Every state is listed, including the ones whose word happens to match the key, so the
 * next screen that needs a name has one place to ask.
 */
/** The word on screen for each stored state. Only one of them differs from the state's own
 *  name — `quarantined` is a database word for what an operator did by hand.
 *
 *  **The row keeps `sellable`, and the tab above it says *Active Stock*** (2026-09-10, at the
 *  operator's request). They are the same set said at two scales, and the two scales want two
 *  words: a tab is a heading over a list and reads as a place — *Active Stock*, beside *Sold*
 *  and *Dead* — while a stamp on one row is an answer about that number, and *sellable* is the
 *  answer. The stored state, the URL (`?availability=sellable`) and the API are the row's word
 *  too, so what the stamp says is what a link carries.
 *
 *  Not *live*, which was the other candidate for both: the **Health** column two cells to the
 *  right prints `ALIVE` and `DEAD` for a different axis entirely — whether the credential still
 *  signs in — so a `LIVE` stamp beside an `ALIVE` stamp would put two words for two different
 *  questions in one row. */
export const AVAILABILITY_LABEL: Record<string, string> = {
  sellable: "sellable",
  unverified: "unverified",
  held: "held",
  locked_2fa: "2FA",
  offered: "offered",
  sold: "sold",
  quarantined: "set aside",
};

export const LIVENESS_TONE: Record<string, Tone> = {
  alive: "good",
  unknown: "neutral",
  dead: "bad",
  banned: "bad",
};

export function toneClass(tone: Tone): string {
  return TONES[tone];
}

export function Pill({
  value,
  kind = "availability",
  tone,
  title,
  dot,
  size = "md",
}: {
  value: string;
  kind?: "availability" | "liveness" | "plain";
  tone?: Tone;
  title?: string;
  /** A leading dot, for states that are also read at a glance from a distance. */
  dot?: boolean;
  size?: "sm" | "md";
}) {
  const resolved =
    tone ?? (kind === "liveness" ? LIVENESS_TONE[value] : AVAILABILITY_TONE[value]) ?? "neutral";
  // A stamp, not a badge (`.stamp` in styles.css): the state is a mark put on the row.
  return (
    <Tooltip tip={title}>
      <span
        className={cx(
          "stamp inline-flex items-center gap-1.5 whitespace-nowrap leading-none",
          size === "sm" ? "h-[17px] px-1.5 text-2xs" : "h-[20px] px-[7px] text-2xs",
          TONES[resolved],
        )}
      >
        {dot && <span className="h-[6px] w-[6px] rounded-full bg-current" />}
        {kind === "availability" ? (AVAILABILITY_LABEL[value] ?? value.replace(/_/g, " ")) : value.replace(/_/g, " ")}
      </span>
    </Tooltip>
  );
}

export function Count({ value, tone = "neutral" }: { value: number; tone?: Tone }) {
  return (
    <span
      className={cx(
        "inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full px-1.5 text-xs font-bold tabular-nums",
        TONES[tone],
      )}
    >
      {value > 99 ? "99+" : value}
    </span>
  );
}

export function Kbd({ children, className }: { children: ReactNode; className?: string }) {
  return <kbd className={cx("kbd", className)}>{children}</kbd>;
}

/* ======================================================================= cells */

/**
 * A phone number, masked by default: screens get shared and recorded. Click reveals it
 * for ten seconds; the copy control always copies the full number, because that is the
 * only thing anyone copies a phone number for.
 */
/** `+998 901234502` — the dial code, a space, and the rest. Falls back to the plain `+number`
 *  when there is no dial code or it does not match the number it was given. */
function spacedNumber(phone: string, dial?: string | null): string {
  const code = (dial ?? "").replace(/\D/g, "");
  if (!code || !phone.startsWith(code)) return `+${phone}`;
  return `+${code} ${phone.slice(code.length)}`;
}

export function PhoneCell({
  phone,
  masked,
  copy = true,
  reveal: forceReveal,
  dial,
}: {
  phone: string;
  masked: string;
  copy?: boolean;
  reveal?: boolean;
  /** The country's dial code, e.g. `+998`. Given one, the number is *printed* with a space
   *  after it — `+998 901234502` — which is how a fifteen-digit string becomes two things a
   *  person can check at a glance rather than one they have to count.
   *
   *  Printed, not stored: what the copy control puts on the clipboard has no space in it,
   *  because the next place it goes is a buyer's chat and a space there is a wrong number. */
  dial?: string | null;
}) {
  const [revealed, setRevealed] = useState(false);
  useEffect(() => {
    if (!revealed) return;
    const timer = setTimeout(() => setRevealed(false), 10_000);
    return () => clearTimeout(timer);
  }, [revealed]);
  const shown = forceReveal || revealed;

  return (
    <span className="group inline-flex items-center gap-1">
      {/* Forced open, the toggle has nothing to toggle — so it does not offer to. It stays a
          button rather than becoming a span because the click must still be swallowed: a bare
          span here would open the row drawer under it. */}
      <Tooltip tip={forceReveal ? undefined : revealed ? "Hide" : "Reveal for 10 seconds"}>
        <button
          type="button"
          onClick={(event) => {
            event.stopPropagation();
            setRevealed((value) => !value);
          }}
          className="press font-mono text-sm tabular-nums text-ink hover:text-accent"
        >
          {shown ? spacedNumber(phone, dial) : masked}
        </button>
      </Tooltip>
      {copy && (
        <span className="opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100 pointer-coarse:opacity-100">
          <CopyButton value={`+${phone}`} label="Copy the full number" />
        </span>
      )}
    </span>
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

export { Flag };

/**
 * Country: a flag, the name a person reads, and the two facts a machine needs — the dial
 * code and the ISO code — in smaller type underneath. One cell, three questions answered.
 */
export function CountryCell({
  iso,
  name,
  dial,
  source,
  compact,
  copy = false,
}: {
  iso: string | null;
  name?: string | null;
  dial?: string | null;
  source?: string;
  /** One line: flag + code. For matrices where the country is the row's title. */
  compact?: boolean;
  /** Offer the country name to the clipboard, the way `PhoneCell` offers the number:
   *  hidden until the cell is hovered, confirming itself, same control. Off by default —
   *  a copy button in the price matrix, where the country *is* the row heading, would be
   *  six hundred buttons for a string already in the URL. */
  copy?: boolean;
}) {
  if (!iso) {
    return (
      <Tooltip tip="No reliable country — excluded from country-targeted runs (R4)">
        <span className="inline-flex items-center gap-2 text-faint">
          <Flag iso={null} size={18} />
          <span>
            <span className="block leading-tight">Unknown</span>
            {!compact && <span className="block text-xs leading-tight">no country</span>}
          </span>
        </span>
      </Tooltip>
    );
  }
  /* The browser's own region names lead, and the API's name is the fallback.
     It used to be the other way round, and the two sources disagree: `phonenumbers` ships a
     CLDR snapshot that still says "Swaziland", while `Intl.DisplayNames` says "Eswatini" —
     so the Inventory and Sales tables named a country one thing while the price matrix, which
     has only the ISO code and therefore always used `countryName`, named it another (§131).
     `countryName` echoes an unrecognised code back upper-cased rather than returning blank,
     so that echo is the signal to fall back rather than a name to print. */
  const resolved = countryName(iso);
  const label = resolved.toUpperCase() === iso.toUpperCase() ? (name ?? resolved) : resolved;
  const code = isoLabel(iso);
  return (
    <Tooltip tip={source === "sidecar" ? `${label} — from the sidecar, not the number` : undefined}>
      <span className={cx("inline-flex min-w-0 items-center gap-2", copy && "group")}>
        <Flag iso={iso} size={compact ? 16 : 20} />
        <span className="min-w-0">
          <span className="block truncate leading-tight text-ink">
            {compact ? code : label}
            {source === "sidecar" && <span className="ml-1 text-warn">*</span>}
          </span>
          {!compact && (
            <span className="block truncate text-xs leading-tight text-faint">
              {dial ? `${dial} · ` : ""}
              {code}
            </span>
          )}
        </span>
        {/* The name, not the ISO code: it is what the cell leads with, what a buyer's chat
            calls the country, and the one of the three that cannot be retyped from memory. */}
        {copy && (
          <span className="shrink-0 opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100 pointer-coarse:opacity-100">
            <CopyButton value={label} label={`Copy ${label}`} />
          </span>
        )}
      </span>
    </Tooltip>
  );
}

/** `02 Sept 2026` — the day a row happened, unambiguous about the month.
 *
 *  Lived in `features/imports/vocabulary` until the Sales table wanted the same two-line
 *  timestamp; a shared date formatter belongs beside `RelativeTime`, not in a feature folder
 *  another feature has to reach into. */
export function dayLabel(value: string): string {
  return new Date(value).toLocaleDateString("en-GB", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
}

/** `13:59` — 24-hour, because a sale at 01:12 and one at 13:12 are different sales. */
export function timeLabel(value: string): string {
  return new Date(value).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
}

export function RelativeTime({ value }: { value: string | null }) {
  if (!value) return <span className="text-faint">never</span>;
  const then = new Date(value);
  const minutes = Math.round((Date.now() - then.getTime()) / 60000);
  /* A time in the future is not "just now".
     This measured `now - then` and tested `minutes < 1`, which is true for every future
     moment however far away — so the two places that pass one, the seller card's *next check*
     and the account page's **Next check** row, both read "just now" about a health check
     thirteen minutes out. Nothing else feeds this a future value today; the Sales page does
     its own deadline arithmetic and says "overdue 48m". */
  const ahead = minutes < 0;
  const size = Math.abs(minutes);
  const span = spanOf(size);
  const label = span === null ? "just now" : ahead ? `in ${span}` : `${span} ago`;
  // One phrase: a value that wraps (a `Row`, a table cell) breaks around it, never inside it.
  return (
    <Tooltip tip={then.toLocaleString()}>
      <span className="whitespace-nowrap">{label}</span>
    </Tooltip>
  );
}

/** Minutes as the largest unit that still reads as a number a person can hold.
 *
 *  This stopped at days, and a chat last touched in 2020 read **2273d ago** — a figure
 *  nobody converts in their head. The units above it are the ones a calendar has: a week
 *  up to a month, a month up to a year, then years. Every screen in the app is fed by this,
 *  so the account page's dead groups, Inventory's oldest imports and the Sales page's first
 *  sale all stop counting in thousands of days at once. */
function spanOf(minutes: number): string | null {
  if (minutes < 1) return null;
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours}h`;
  const days = Math.round(minutes / 1440);
  if (days < 14) return `${days}d`;
  if (days < 60) return `${Math.round(days / 7)}w`;
  if (days < 365) return `${Math.round(days / 30)}mo`;
  const years = days / 365;
  // 18 months is "1.5y", not "2y" — a half is the one decimal worth carrying, and only
  // while the number is small enough for it to mean anything.
  return years < 10 ? `${(Math.round(years * 2) / 2).toString()}y` : `${Math.round(years)}y`;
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
  return <span className={cx("font-mono tabular-nums", tone)}>{label}</span>;
}

/** Integer cents, formatted. The API never sends a float and neither does this. */
/** `1 country`, `3 countries`. Three headers read "1 countries" before this existed. */
export function plural(count: number, one: string, many = `${one}s`): string {
  return `${count} ${count === 1 ? one : many}`;
}

export function money(cents: number | null | undefined, currency = "USD"): string {
  if (cents === null || cents === undefined) return "—";
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(cents);
  const symbol = currency === "USD" ? "$" : `${currency} `;
  return `${sign}${symbol}${Math.floor(abs / 100)}.${String(abs % 100).padStart(2, "0")}`;
}

/** A definition row — label left, value right.
 *
 *  A value too long for the row wraps onto a second line rather than being cut. It was cut, with
 *  no title to read it by: on a buyer's card at 1280px wide, *Lately* lost "1 credited · last
 *  8m ago" and *Prices* lost how old the prices were. A value is a fact; a row can be taller. */
export function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-line py-1.5 last:border-0">
      <span className="shrink-0 text-sm text-muted">{label}</span>
      <span className="min-w-0 break-words text-right text-sm text-ink">{children}</span>
    </div>
  );
}

/** Numbered steps, for guides and multi-step panels. */
export function Steps({
  steps,
  active,
}: {
  steps: { title: ReactNode; body?: ReactNode; done?: boolean }[];
  active?: number;
}) {
  return (
    <ol className="space-y-0">
      {steps.map((step, index) => {
        const isActive = active === index;
        const last = index === steps.length - 1;
        return (
          <li key={index} className="relative flex gap-3 pb-4 last:pb-0">
            {!last && (
              <span
                className={cx(
                  "absolute left-[11px] top-6 h-[calc(100%-18px)] w-px",
                  step.done ? "bg-good" : "bg-line",
                )}
              />
            )}
            <span
              className={cx(
                "relative z-10 flex h-[23px] w-[23px] shrink-0 items-center justify-center rounded-full text-xs font-bold",
                step.done
                  ? "bg-good text-good-ink"
                  : isActive
                    ? "bg-accent text-accent-ink"
                    : "bg-sunken text-faint ring-1 ring-line-strong",
              )}
            >
              {step.done ? <Icon.Check size={12} {...ICON} /> : index + 1}
            </span>
            <div className="min-w-0 flex-1 pt-[3px]">
              <p
                className={cx(
                  "text-base font-medium leading-snug",
                  isActive ? "text-ink" : step.done ? "text-muted" : "text-ink",
                )}
              >
                {step.title}
              </p>
              {step.body && (
                <div className="mt-0.5 text-sm leading-relaxed text-muted">{step.body}</div>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

/** A flat progress bar. */
export function Progress({
  value,
  max,
  tone = "accent",
  className,
}: {
  value: number;
  max: number;
  tone?: "accent" | "good" | "warn" | "bad";
  className?: string;
}) {
  const fill = {
    accent: "bg-accent",
    good: "bg-good",
    warn: "bg-warn",
    bad: "bg-bad",
  }[tone];
  const pct = max > 0 ? Math.min(100, Math.round((value / max) * 100)) : 0;
  return (
    <div
      className={cx("h-[6px] w-full overflow-hidden rounded-full bg-sunken", className)}
      role="progressbar"
      aria-valuenow={value}
      aria-valuemax={max}
    >
      <div className={cx("h-full rounded-full transition-[width] duration-300", fill)} style={{ width: `${pct}%` }} />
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
  hint?: ReactNode;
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
        <span className="mb-1 flex h-10 w-10 items-center justify-center rounded-[10px] bg-sunken text-faint ring-1 ring-line">
          {icon}
        </span>
      )}
      <p className="text-base font-semibold text-ink">{title}</p>
      {hint && <p className="max-w-sm text-sm leading-relaxed text-muted">{hint}</p>}
      {action && <div className="mt-2">{action}</div>}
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
    <div className="m-2 rounded-[7px] bg-bad-soft p-3">
      <div className="flex items-start gap-2">
        <Icon.Alert size={14} {...ICON} className="mt-0.5 shrink-0 text-bad" />
        <div className="min-w-0 flex-1">
          <p className="text-base font-medium text-bad">
            {problem?.detail ?? (error as Error)?.message ?? "Something went wrong."}
          </p>
          {(problem?.code || problem?.correlation_id) && (
            <p className="mt-0.5 font-mono text-xs text-bad">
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
  const widths = ["w-28", "w-14", "w-20", "w-16", "w-24", "w-12", "w-20"];
  return (
    <div>
      {Array.from({ length: rows }).map((_, row) => (
        <div key={row} className="flex h-[36px] items-center gap-5 border-b border-line px-3">
          {Array.from({ length: cols }).map((_, col) => (
            <div key={col} className={cx("h-2.5 rounded shimmer", widths[col % widths.length])} />
          ))}
        </div>
      ))}
    </div>
  );
}

export function SkeletonTiles({ count = 4 }: { count?: number }) {
  const cols = (count <= 2 ? count : count <= 4 ? count : 5) as 1 | 2 | 3 | 4 | 5;
  return (
    <Grid cols={cols}>
      {Array.from({ length: count }).map((_, index) => (
        <div key={index} className="panel p-2.5 sm:px-3.5 sm:py-3">
          <div className="h-2 w-14 rounded shimmer" />
          <div className="mt-3 h-5 w-16 rounded shimmer" />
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
      className="flex items-center justify-center gap-2 text-sm text-muted"
      style={{ padding: `${pad * 4}px 0` }}
    >
      <Icon.Spinner size={13} {...ICON} className="animate-spin" />
      {label}
    </div>
  );
}

/* ==================================================================== controls */

const BUTTON_VARIANTS = {
  primary: "bg-accent text-accent-ink hover:bg-accent-hover border border-transparent shadow-xs hover:shadow-sm transition-all",
  default: "border border-line bg-surface text-ink hover:bg-sunken hover:border-line-strong shadow-xs transition-all",
  soft: "border border-accent-line/40 bg-accent-soft text-accent hover:bg-accent-line/70 transition-all",
  danger: "bg-bad text-bad-ink hover:opacity-95 border border-transparent shadow-xs hover:shadow-sm transition-all",
  subtle: "border border-transparent bg-sunken text-ink hover:bg-neutral-soft transition-all",
  ghost: "border border-transparent text-muted hover:bg-sunken hover:text-ink transition-all",
  link: "border border-transparent text-accent hover:underline px-0",
} as const;

const BUTTON_SIZES = {
  sm: "h-[26px] gap-1 px-2 text-sm",
  md: "h-[30px] gap-1.5 px-2.5 text-sm",
  lg: "h-[36px] gap-2 px-3.5 text-base",
} as const;

/** A button. Its `title` is shown as a `Tooltip`, not the browser's own; on a disabled button
 *  the title is the reason, and the button stays reachable by the keyboard so it can be read. */
export function Button({
  variant = "default",
  size = "md",
  className,
  loading,
  children,
  title,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: keyof typeof BUTTON_VARIANTS;
  size?: keyof typeof BUTTON_SIZES;
  loading?: boolean;
}) {
  return (
    <Tooltip tip={title}>
      <button
        type="button"
        {...props}
        disabled={props.disabled || loading}
        className={cx(
          "press inline-flex items-center justify-center whitespace-nowrap rounded-[6px] font-medium",
          "disabled:cursor-not-allowed disabled:opacity-45",
          BUTTON_SIZES[size],
          BUTTON_VARIANTS[variant],
          className,
        )}
      >
        {loading && <Icon.Spinner size={12} {...ICON} className="animate-spin" />}
        {children}
      </button>
    </Tooltip>
  );
}

/** An icon with a name. The name is its `aria-label` and its tooltip; a `title`, when given, is
 *  the longer sentence the tooltip shows instead, and is read as the button's description. */
export function IconButton({
  label,
  className,
  active,
  size = "md",
  children,
  tone,
  title,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  label: string;
  active?: boolean;
  size?: "sm" | "md";
  /** The button's own colour.
   *
   *  Pass this rather than a `text-*` class in `className`: the default branch below applies
   *  `text-muted`, and Tailwind resolves competing utilities by **stylesheet order, not
   *  attribute order** — so `text-good` (alphabetically before `text-muted`) silently lost
   *  while `text-warn` (after it) won, and a green tick rendered grey next to an amber clock
   *  that rendered correctly. Setting the colour here means nothing competes.
   *
   *  `danger` is the muted-until-hover destructive treatment; the other three are stated. */
  tone?: "good" | "warn" | "bad" | "danger";
}) {
  const toned =
    tone === "good"
      ? "text-good hover:bg-good-soft"
      : tone === "warn"
        ? "text-warn hover:bg-warn-soft"
        : tone === "bad"
          ? "text-bad hover:bg-bad-soft"
          : tone === "danger"
            ? "text-muted hover:bg-bad-soft hover:text-bad"
            : "text-muted hover:bg-sunken hover:text-ink";
  return (
    <Tooltip tip={title ?? label} describes={!!title}>
      <button
        type="button"
        {...props}
        aria-label={label}
        className={cx(
          "press inline-flex items-center justify-center rounded-[6px]",
          size === "sm" ? "h-[24px] w-[24px]" : "h-[30px] w-[30px]",
          active ? "bg-accent-soft text-accent" : toned,
          "disabled:cursor-not-allowed disabled:opacity-45",
          className,
        )}
      >
        {children}
      </button>
    </Tooltip>
  );
}

/**
 * A labelled form control, with a hint under it or, when something is wrong, the error (§253).
 *
 * It used to be one `<label>` around the lot, which named the control with the label *and* the
 * hint *and* the error run together, tied neither sentence to the control, and said an error only
 * in colour on the sentence: the box itself looked fine. Now:
 *
 *  - **One control** (an `input`, `select` or `textarea`, or a component that passes its props on
 *    to one, like `SecretInput`): the label is its `<label for>`, the hint or the error is its
 *    `aria-describedby`, and an error sets `aria-invalid` on it, which `inputClass` draws as the
 *    bad rule. The error is also said aloud when it appears (`role="alert"`).
 *  - **Several controls** (a set of checkboxes): the label names the group and the hint
 *    describes it.
 */
export function Field({
  label,
  hint,
  error,
  children,
  right,
}: {
  label: string;
  hint?: ReactNode;
  error?: string | null;
  children: ReactNode;
  right?: ReactNode;
}) {
  const base = useId();
  const labelId = `${base}-label`;
  const noteId = `${base}-note`;
  const described = error || hint ? noteId : undefined;
  const invalid = !!error;

  const one = isValidElement(children) && controls(children) ? (children as ReactElement<Record<string, unknown>>) : null;
  const controlId = (one?.props.id as string | undefined) ?? `${base}-control`;
  const note = error ? (
    <span id={noteId} role="alert" className="mt-1 block text-xs text-bad">
      {error}
    </span>
  ) : (
    hint && (
      <span id={noteId} className="mt-1 block text-xs leading-snug text-muted">
        {hint}
      </span>
    )
  );

  if (one) {
    const theirs = one.props["aria-describedby"] as string | undefined;
    return (
      <div className="block">
        <span className="mb-1 flex items-center justify-between text-sm font-medium text-muted">
          <label id={labelId} htmlFor={controlId}>
            {label}
          </label>
          {right}
        </span>
        {cloneElement(one, {
          id: controlId,
          "aria-describedby": [theirs, described].filter(Boolean).join(" ") || undefined,
          "aria-invalid": invalid || (one.props["aria-invalid"] as boolean | undefined) || undefined,
        })}
        {note}
      </div>
    );
  }
  return (
    <div role="group" aria-labelledby={labelId} aria-describedby={described} className="block">
      <span className="mb-1 flex items-center justify-between text-sm font-medium text-muted">
        <span id={labelId}>{label}</span>
        {right}
      </span>
      {children}
      {note}
    </div>
  );
}

/** A form control, or a component standing for one: anything but a layout element. */
function controls(element: ReactElement): boolean {
  if (typeof element.type !== "string") return true;
  return element.type === "input" || element.type === "select" || element.type === "textarea";
}

/** An error is drawn on the box, not only in the sentence under it: `aria-invalid` (which
 *  `Field` sets) turns the border and the focus ring to the bad colour (§253). */
export const inputClass =
  "h-[30px] w-full rounded-[6px] border border-line-strong bg-surface px-2.5 text-base text-ink " +
  "placeholder:text-faint outline-none transition-[border-color,box-shadow] focus:border-accent " +
  "focus:shadow-[0_0_0_3px_var(--c-accent-soft)] disabled:cursor-not-allowed disabled:opacity-60 " +
  "aria-invalid:border-bad aria-invalid:focus:border-bad aria-invalid:focus:shadow-[0_0_0_3px_var(--c-bad-soft)]";

export const selectClass = cx(inputClass, "cursor-pointer pr-7");

export const textareaClass = cx(inputClass, "h-auto min-h-[80px] resize-y py-2 leading-relaxed");

/**
 * A password or vault-key field with the one control such a field needs: show me what I
 * typed. Two long secrets entered blind is how a wrong vault key
 * costs one of the five attempts the vault allows.
 *
 * The eye is a real button — focusable, named, `aria-pressed` — but a mouse click on it
 * keeps the caret in the field, so revealing does not mean re-clicking into the box.
 */
export function SecretInput({
  value,
  onChange,
  className,
  defaultShown = false,
  capsHint,
  ...props
}: Omit<React.InputHTMLAttributes<HTMLInputElement>, "type" | "value" | "onChange"> & {
  value: string;
  onChange: (next: string) => void;
  /** Start revealed — for a password an owner types to hand over, not one of their own. */
  defaultShown?: boolean;
  /** Say so when Caps Lock is on. For the gate, where a wrong secret costs an attempt. */
  capsHint?: boolean;
}) {
  const [shown, setShown] = useState(defaultShown);
  const [caps, setCaps] = useState(false);
  const watchCaps = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (!capsHint) return;
    // `getModifierState` is the only honest read of the key: there is no event for the lamp
    // itself, so it is sampled on every key that reaches the field, including the Caps Lock
    // press that turned it on.
    setCaps(event.getModifierState("CapsLock"));
  };
  return (
    <div className="relative">
      <input
        {...props}
        type={shown ? "text" : "password"}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={watchCaps}
        onKeyUp={watchCaps}
        onBlur={(event) => {
          setCaps(false);
          props.onBlur?.(event);
        }}
        className={cx(inputClass, caps && !shown ? "pr-14" : "pr-8", className)}
      />
      {/* The stamp is drawn with no pointer events, so its old `title` never showed to anyone.
          Said aloud instead, once, when Caps Lock goes on. */}
      <span role="status" className="sr-only">
        {caps && !shown ? "Caps Lock is on" : ""}
      </span>
      {caps && !shown && (
        <span
          aria-hidden="true"
          className="stamp pointer-events-none absolute right-7 top-1/2 -translate-y-1/2 bg-warn-soft px-1 py-px text-2xs text-warn"
        >
          Caps
        </span>
      )}
      <Tooltip tip={shown ? "Hide what you typed" : "Show what you typed"} describes={false}>
        <button
          type="button"
          aria-label={shown ? "Hide what you typed" : "Show what you typed"}
          aria-pressed={shown}
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => setShown((current) => !current)}
          className="press absolute right-1.5 top-1/2 -translate-y-1/2 rounded p-0.5 text-faint hover:text-ink"
        >
          {shown ? <Icon.EyeOff size={13} {...ICON} /> : <Icon.Eye size={13} {...ICON} />}
        </button>
      </Tooltip>
    </div>
  );
}

/**
 * The mark. A numero sign, because that is what this app is about: numbers, in a ledger.
 *
 * Shared by the rail's head and the gate, which is the whole reason it lives here rather
 * than beside one of them.
 */
export function BrandMark({
  size = 30,
  className,
  interactive = true,
}: {
  size?: number;
  className?: string;
  interactive?: boolean;
}) {
  const id = useId();
  const containerRef = useRef<HTMLDivElement>(null);
  const leftPupilRef = useRef<SVGGElement>(null);
  const rightPupilRef = useRef<SVGGElement>(null);
  const headRef = useRef<SVGGElement>(null);
  const isHoveredRef = useRef(false);

  useEffect(() => {
    if (!interactive) return;

    let rafId: number | null = null;
    let idleTimeout: ReturnType<typeof setTimeout> | null = null;
    let typingTimeout: ReturnType<typeof setTimeout> | null = null;

    const setPupilTransform = (
      x: number,
      y: number,
      scale = 1,
      transition = "transform 90ms cubic-bezier(0.2, 0.8, 0.4, 1)",
    ) => {
      const transform = `translate(${x.toFixed(2)}px, ${y.toFixed(2)}px) scale(${scale})`;
      if (leftPupilRef.current) {
        leftPupilRef.current.style.transition = transition;
        leftPupilRef.current.style.transform = transform;
      }
      if (rightPupilRef.current) {
        rightPupilRef.current.style.transition = transition;
        rightPupilRef.current.style.transform = transform;
      }
    };

    const setHeadTransform = (
      x: number,
      y: number,
      rotateDeg: number,
      scale = 1,
      transition = "transform 110ms cubic-bezier(0.2, 0.8, 0.4, 1)",
    ) => {
      if (headRef.current) {
        headRef.current.style.transition = transition;
        headRef.current.style.transform = `translate(${x.toFixed(2)}px, ${y.toFixed(2)}px) rotate(${rotateDeg.toFixed(2)}deg) scale(${scale})`;
      }
    };

    const clearTransforms = () => {
      if (leftPupilRef.current) {
        leftPupilRef.current.style.transition = "transform 400ms ease-out";
        leftPupilRef.current.style.transform = "";
      }
      if (rightPupilRef.current) {
        rightPupilRef.current.style.transition = "transform 400ms ease-out";
        rightPupilRef.current.style.transform = "";
      }
      if (headRef.current) {
        headRef.current.style.transition = "transform 450ms ease-out";
        headRef.current.style.transform = "";
      }
    };

    const resetIdleTimer = () => {
      if (idleTimeout) clearTimeout(idleTimeout);
      idleTimeout = setTimeout(() => {
        if (!isHoveredRef.current) {
          clearTransforms();
        }
      }, 3200);
    };

    const handlePointerMove = (e: PointerEvent) => {
      if (isHoveredRef.current) return;
      if (typingTimeout) return;

      if (rafId) cancelAnimationFrame(rafId);
      rafId = requestAnimationFrame(() => {
        const el = containerRef.current;
        if (!el) return;
        const rect = el.getBoundingClientRect();
        const centerX = rect.left + rect.width / 2;
        const centerY = rect.top + rect.height / 2;

        const dx = e.clientX - centerX;
        const dy = e.clientY - centerY;
        const dist = Math.hypot(dx, dy);

        if (dist === 0) return;

        // Smooth pupil tracking across screen reach (up to 480px)
        const factor = Math.min(dist / 480, 1);
        const maxOffset = 2.4;
        const offset = factor * maxOffset;
        const angle = Math.atan2(dy, dx);

        const targetX = Math.cos(angle) * offset;
        const targetY = Math.sin(angle) * offset;

        setPupilTransform(targetX, targetY, 1);

        // 3D subtle head tilt & turn towards cursor direction
        const winW = window.innerWidth || 1200;
        const winH = window.innerHeight || 800;
        const normDx = Math.max(-1, Math.min(1, dx / (winW * 0.45)));
        const normDy = Math.max(-1, Math.min(1, dy / (winH * 0.45)));
        const tiltX = normDx * 1.8;
        const tiltY = normDy * 1.4;
        const rot = normDx * 2.8;

        setHeadTransform(tiltX, tiltY, rot, 1);
        resetIdleTimer();
      });
    };

    const handleKeyDown = () => {
      if (isHoveredRef.current) return;

      // When operator types on keyboard, eyes glance down at input activity
      setPupilTransform(0, 2.1, 1.08, "transform 60ms ease-out");
      setHeadTransform(0, 0.8, 0, 1, "transform 80ms ease-out");
      resetIdleTimer();

      if (typingTimeout) clearTimeout(typingTimeout);
      typingTimeout = setTimeout(() => {
        typingTimeout = null;
      }, 650);
    };

    window.addEventListener("pointermove", handlePointerMove, { passive: true });
    window.addEventListener("keydown", handleKeyDown, { passive: true });

    return () => {
      if (rafId) cancelAnimationFrame(rafId);
      if (idleTimeout) clearTimeout(idleTimeout);
      if (typingTimeout) clearTimeout(typingTimeout);
      window.removeEventListener("pointermove", handlePointerMove);
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [interactive]);

  const handleMouseEnter = () => {
    isHoveredRef.current = true;
    if (leftPupilRef.current && rightPupilRef.current) {
      leftPupilRef.current.style.transition = "transform 140ms cubic-bezier(0.2, 0.9, 0.3, 1.2)";
      rightPupilRef.current.style.transition = "transform 140ms cubic-bezier(0.2, 0.9, 0.3, 1.2)";
      leftPupilRef.current.style.transform = "translate(0px, 0px) scale(1.2)";
      rightPupilRef.current.style.transform = "translate(0px, 0px) scale(1.2)";
    }
    if (headRef.current) {
      headRef.current.style.transition = "transform 160ms cubic-bezier(0.2, 0.9, 0.3, 1.3)";
      headRef.current.style.transform = "translate(0px, -1.2px) scale(1.03)";
    }
  };

  const handleMouseLeave = () => {
    isHoveredRef.current = false;
    if (leftPupilRef.current && rightPupilRef.current) {
      leftPupilRef.current.style.transition = "transform 350ms ease-out";
      rightPupilRef.current.style.transition = "transform 350ms ease-out";
      leftPupilRef.current.style.transform = "";
      rightPupilRef.current.style.transform = "";
    }
    if (headRef.current) {
      headRef.current.style.transition = "transform 400ms ease-out";
      headRef.current.style.transform = "";
    }
  };

  // Safe DOM IDs without colons for SVG urls
  const safeId = id.replace(/:/g, "_");
  const gradId = `saba-g-${safeId}`;
  const headClipId = `head-clip-${safeId}`;
  const leftLensId = `left-lens-${safeId}`;
  const rightLensId = `right-lens-${safeId}`;
  const beamGradId = `beam-grad-${safeId}`;

  return (
    <div
      ref={containerRef}
      onMouseEnter={handleMouseEnter}
      onMouseLeave={handleMouseLeave}
      className={cx(
        "relative shrink-0 select-none flex items-center justify-center transition-transform duration-200 hover:scale-105",
        className,
      )}
      style={{ width: size, height: size }}
      title="Saba Autonomous Security Sentinel"
    >
      <svg
        viewBox="0 0 64 64"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        className="w-full h-full object-contain drop-shadow-[0_2px_8px_rgba(2,132,199,0.3)]"
        aria-hidden="true"
      >
        <defs>
          <linearGradient id={gradId} x1="0" y1="0" x2="64" y2="64">
            <stop offset="0%" stopColor="#00e5ff" />
            <stop offset="50%" stopColor="#1de9b6" />
            <stop offset="100%" stopColor="#c860ff" />
          </linearGradient>

          <clipPath id={headClipId}>
            <rect x="18" y="13.5" width="28" height="19" rx="6.5" />
          </clipPath>

          <clipPath id={leftLensId}>
            <ellipse cx="25.5" cy="22.5" rx="3.2" ry="4.2" />
          </clipPath>
          <clipPath id={rightLensId}>
            <ellipse cx="38.5" cy="22.5" rx="3.2" ry="4.2" />
          </clipPath>

          <linearGradient id={beamGradId} x1="18" y1="0" x2="46" y2="0" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#00e5ff" stopOpacity="0" />
            <stop offset="50%" stopColor="#00e5ff" stopOpacity="0.95" />
            <stop offset="100%" stopColor="#1de9b6" stopOpacity="0" />
          </linearGradient>
        </defs>

        {/* Modern Squircle Badge Container */}
        <rect
          className="anim-frame"
          x="2.5"
          y="2.5"
          width="59"
          height="59"
          rx="14"
          fill="#040a14"
          stroke={`url(#${gradId})`}
          strokeWidth="1.8"
        />
        <rect
          x="4"
          y="4"
          width="56"
          height="56"
          rx="12.5"
          fill="none"
          stroke="#ffffff"
          strokeWidth="0.5"
          strokeOpacity="0.12"
        />

        {/* Robot Group with Floating Animation & Cursor Tracking 3D Tilt */}
        <g className="anim-body">
          <g ref={headRef} style={{ transformOrigin: "32px 28px" }}>
            {/* Antenna Pole */}
            <line x1="32" y1="12" x2="32" y2="7" stroke="#00e5ff" strokeWidth="1.5" strokeLinecap="round" />

            {/* Radiating antenna radar wave */}
            <circle className="anim-wave" cx="32" cy="6" r="2.4" fill="none" stroke="#00e5ff" strokeWidth="0.8" />

            {/* Antenna Tip with Glowing Beacon Pulse */}
            <circle className="anim-beacon" cx="32" cy="6" r="1.8" fill="#00e5ff" />

            {/* Cute Headphone Ear Pods */}
            <rect x="13" y="18" width="3.5" height="10" rx="1.75" fill={`url(#${gradId})`} />
            <rect x="47.5" y="18" width="3.5" height="10" rx="1.75" fill={`url(#${gradId})`} />

            {/* Chubby Helmet Outer Shell */}
            <rect
              x="15"
              y="11"
              width="34"
              height="24"
              rx="9"
              fill="#060e1c"
              stroke={`url(#${gradId})`}
              strokeWidth="1.2"
            />

            {/* Visor Faceplate Screen */}
            <rect
              x="18"
              y="13.5"
              width="28"
              height="19"
              rx="6.5"
              fill="#020610"
            />

            {/* Visor Specular Glass Gloss Curve */}
            <path
              d="M 19.5 15.5 C 24 14.5, 40 14.5, 44.5 15.5 C 45 17, 43 19.5, 38 20 C 30 20.5, 22 18, 19.5 15.5 Z"
              fill="#ffffff"
              opacity="0.18"
            />

            {/* Laser Scanner Beam Sweeping across visor */}
            <g clipPath={`url(#${headClipId})`}>
              <line className="anim-beam" x1="18" y1="0" x2="46" y2="0" stroke={`url(#${beamGradId})`} strokeWidth="1.2" />
            </g>

            {/* Eyes Monitoring Assembly with Blinking */}
            <g className="anim-eyes-blink">
              {/* Left Eye: Sclera */}
              <ellipse className="anim-socket" cx="25.5" cy="22.5" rx="3.2" ry="4.2" fill="#00e5ff" opacity="0.95" />

              {/* Right Eye: Sclera */}
              <ellipse className="anim-socket" cx="38.5" cy="22.5" rx="3.2" ry="4.2" fill="#1de9b6" opacity="0.95" />

              {/* Left Pupil (Active Monitoring Tracking clipped to lens) */}
              <g clipPath={`url(#${leftLensId})`}>
                <g ref={leftPupilRef} className="anim-pupil" style={{ transformOrigin: "25.5px 22.5px" }}>
                  <circle cx="25.5" cy="22.5" r="1.8" fill="#020610" />
                  <circle cx="26.3" cy="21.3" r="0.8" fill="#ffffff" opacity="0.95" />
                  <circle cx="24.5" cy="23.5" r="0.4" fill="#ffffff" opacity="0.85" />
                </g>
              </g>

              {/* Right Pupil (Active Monitoring Tracking clipped to lens) */}
              <g clipPath={`url(#${rightLensId})`}>
                <g ref={rightPupilRef} className="anim-pupil" style={{ transformOrigin: "38.5px 22.5px" }}>
                  <circle cx="38.5" cy="22.5" r="1.8" fill="#020610" />
                  <circle cx="39.3" cy="21.3" r="0.8" fill="#ffffff" opacity="0.95" />
                  <circle cx="37.5" cy="23.5" r="0.4" fill="#ffffff" opacity="0.85" />
                </g>
              </g>
            </g>

            {/* Soft Anime Blush Cheeks */}
            <ellipse cx="21" cy="26" rx="1.8" ry="0.9" fill="#ff4081" opacity="0.4" />
            <ellipse cx="43" cy="26" rx="1.8" ry="0.9" fill="#ff4081" opacity="0.4" />

            {/* Friendly Digital Smile */}
            <path d="M 30 26 Q 32 27.8 34 26" stroke="#00e5ff" strokeWidth="1" strokeLinecap="round" fill="none" />
          </g>
        </g>

        {/* SABA CENTER Pill Ribbon Badge */}
        <g>
          <rect
            x="7.5"
            y="42.5"
            width="49"
            height="13"
            rx="6.5"
            fill="#060d1c"
            stroke={`url(#${gradId})`}
            strokeWidth="0.9"
          />
          <circle cx="11.5" cy="49" r="0.9" fill="#00e5ff" opacity="0.85" />
          <circle cx="52.5" cy="49" r="0.9" fill="#00ffb3" opacity="0.85" />
          <text
            x="32"
            y="51.2"
            textAnchor="middle"
            fontFamily="-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif"
            fontSize="5.4"
            fontWeight="900"
            letterSpacing="0.8"
            fill="#ffffff"
          >
            SABA <tspan fill="#00e5ff">CENTER</tspan>
          </text>
        </g>
      </svg>
    </div>
  );
}

export function SearchInput({
  value,
  onChange,
  placeholder = "Search",
  className,
  autoFocus,
  shortcut,
  inputRef,
}: {
  value: string;
  onChange: (next: string) => void;
  placeholder?: string;
  className?: string;
  autoFocus?: boolean;
  /** A key hint drawn at the right-hand end, e.g. "/". */
  shortcut?: string;
  inputRef?: React.Ref<HTMLInputElement>;
}) {
  return (
    <div className={cx("relative", className)}>
      <Icon.Search
        size={13}
        {...ICON}
        className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-faint"
      />
      <input
        ref={inputRef}
        value={value}
        autoFocus={autoFocus}
        placeholder={placeholder}
        // A placeholder goes the moment something is typed; the name must not go with it.
        aria-label={placeholder}
        onChange={(event) => onChange(event.target.value)}
        className={cx(inputClass, "pl-[28px]", value ? "pr-7" : shortcut ? "pr-9" : "")}
      />
      {value ? (
        <button
          type="button"
          onClick={() => onChange("")}
          aria-label="Clear"
          className="press absolute right-1.5 top-1/2 -translate-y-1/2 rounded p-0.5 text-faint hover:text-ink"
        >
          <Icon.X size={11} {...ICON} />
        </button>
      ) : (
        shortcut && (
          <span className="pointer-events-none absolute right-1.5 top-1/2 -translate-y-1/2">
            <Kbd>{shortcut}</Kbd>
          </span>
        )
      )}
    </div>
  );
}

/** Mutually exclusive choices, all visible. Better than a dropdown at five or fewer. */
/** What a segment's count is about, when it is about something: stock that can go, a fate, a
 *  wait. The open segment inverts its count whatever the tone, so the pill reads as one piece.
 *
 *  The same tones as a `Pill`, drawn by the same `toneClass`: a copy of five of the six had
 *  been made for the counts, and the counts had drifted from the stamps they count (§271). */
export type SegmentTone = Tone;

export function Segmented<T extends string>({
  options,
  value,
  onChange,
  size = "md",
  ariaLabel,
}: {
  /** `count: null` is a count still on its way: a pill the size of one, breathing, so the tab
   *  neither reads zero nor widens when the number lands. `undefined` is no count at all. */
  options: { value: T; label: ReactNode; title?: string; count?: number | null; tone?: SegmentTone }[];
  value: T;
  onChange: (next: T) => void;
  size?: "sm" | "md";
  /** What the group of buttons is choosing between.
   *
   *  Needed wherever the visible label beside the control has been removed for density: the
   *  buttons then read as "24h, 3d, 7d, 30d, All" with nothing saying they are a date range,
   *  and a screen reader has no toolbar to infer it from. */
  ariaLabel?: string;
}) {
  // One choice out of a few, so a `radiogroup` (§252): one tab stop for the group, and the
  // arrows move the choice, which is what a segmented control is — not a row of toggles.
  const buttons = useRef(new Map<T, HTMLButtonElement>());
  const group = useRef<HTMLDivElement | null>(null);
  const current = options.some((option) => option.value === value) ? value : options[0]?.value;
  const onKey = (event: React.KeyboardEvent, index: number) => {
    const next = arrowTo(event.key, index, options.length, "both");
    if (next === null) return;
    event.preventDefault();
    const option = options[next];
    onChange(option.value);
    buttons.current.get(option.value)?.focus();
  };

  /* **Which one is open, at a glance** (2026-09-18, §269, the operator on Inventory's tabs:
     *"right now confusing which tab I am, make it more modern UI and add little animation"*).
     The open segment was `bg-surface` on `bg-sunken` — in the dark theme #141c17 on #111814,
     a difference the eye cannot find. It is a solid accent pill now, and one pill: it is drawn
     once, under the buttons, and **slides** to the segment chosen, so the move itself says where
     you went. Measured off the open button after every render that could move it — a count
     changing its width, the window resizing — and placed without a transition the first time,
     so a page does not open on a pill sliding in from the left edge. */
  const [thumb, setThumb] = useState<{ left: number; width: number; moved: boolean } | null>(null);
  /* The pill marks the open segment, and only an open one. When the value is none of these — a
     filter this bar has no tab for (the Dashboard's 2FA slice, `?ready=true`, a tab whose count
     fell to 0) — nothing is drawn: measured off `current`, which falls back to the first option
     for the keyboard's sake, the pill sat on *Active Stock* over rows that were not its (§271). */
  const chosen = options.some((option) => option.value === value) ? value : undefined;
  const open = useRef(chosen);
  open.current = chosen;
  const place = useCallback(() => {
    const button = open.current !== undefined ? buttons.current.get(open.current) : undefined;
    if (!button || !group.current) {
      setThumb(null);
      return;
    }
    const left = button.offsetLeft;
    const width = button.offsetWidth;
    // The same place is the same state, so an unchanged measure re-renders nothing.
    setThumb((was) =>
      was && was.left === left && was.width === width ? was : { left, width, moved: was !== null },
    );
  }, []);
  // After every render: the choice, or a count beside it, may have moved the open button.
  useLayoutEffect(place);
  // And when the group itself changes size without a render here — the window, a font.
  useEffect(() => {
    if (typeof ResizeObserver === "undefined" || !group.current) return;
    const observer = new ResizeObserver(place);
    observer.observe(group.current);
    return () => observer.disconnect();
  }, [place]);

  return (
    <div
      ref={group}
      role="radiogroup"
      aria-label={ariaLabel}
      className="relative inline-flex gap-[2px] rounded-[8px] border border-line-strong bg-sunken p-[2px]"
    >
      {thumb && (
        <span
          aria-hidden
          className={cx(
            "absolute top-[2px] bottom-[2px] rounded-[6px] bg-accent shadow-[0_1px_3px_rgba(0,0,0,0.25)]",
            thumb.moved && "transition-[transform,width] duration-[260ms] ease-[cubic-bezier(0.3,1.25,0.4,1)]",
          )}
          style={{ left: 0, width: thumb.width, transform: `translateX(${thumb.left}px)` }}
        />
      )}
      {options.map((option, index) => {
        const active = value === option.value;
        return (
          <Tooltip key={option.value} tip={option.title}>
            <button
              ref={(node) => {
                if (node) buttons.current.set(option.value, node);
                else buttons.current.delete(option.value);
              }}
              type="button"
              role="radio"
              aria-checked={active}
              tabIndex={option.value === current ? 0 : -1}
              onClick={() => onChange(option.value)}
              onKeyDown={(event) => onKey(event, index)}
              className={cx(
                "press relative z-[1] inline-flex items-center gap-1.5 rounded-[6px] font-medium transition-colors duration-200",
                size === "sm" ? "h-[24px] px-2.5 text-sm" : "h-[26px] px-3 text-sm",
                active
                  ? cx("text-accent-ink", !thumb && "bg-accent")
                  : "text-muted hover:bg-surface hover:text-ink",
              )}
            >
              {option.label}
              {option.count !== undefined && (
                <span
                  className={cx(
                    "rounded-full px-1.5 text-2xs font-semibold tabular-nums transition-colors duration-200",
                    active
                      ? "bg-[color-mix(in_srgb,var(--c-accent-ink)_18%,transparent)] text-accent-ink"
                      : toneClass(option.tone ?? "neutral"),
                  )}
                >
                  {option.count ?? (
                    <span aria-hidden className="inline-block h-1.5 w-3 rounded-full align-middle shimmer" />
                  )}
                </span>
              )}
            </button>
          </Tooltip>
        );
      })}
    </div>
  );
}

export function Checkbox({
  checked,
  onChange,
  label,
  indeterminate,
  description,
  ariaLabel,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label?: ReactNode;
  indeterminate?: boolean;
  description?: ReactNode;
  /** The box's name when it has no `label` beside it — a table's row boxes. Without one it was
   *  read as "checkbox, not checked" twenty-eight times down Inventory (§253). */
  ariaLabel?: string;
}) {
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (ref.current) ref.current.indeterminate = !!indeterminate && !checked;
  }, [indeterminate, checked]);

  const input = (
    <input
      ref={ref}
      type="checkbox"
      aria-label={label ? undefined : ariaLabel}
      checked={checked}
      onChange={(event) => onChange(event.target.checked)}
      onClick={(event) => event.stopPropagation()}
      className="h-[14px] w-[14px] shrink-0 cursor-pointer rounded accent-[var(--c-accent)]"
    />
  );

  if (!label) return input;
  if (description) {
    return (
      <label className="flex cursor-pointer select-none items-start gap-2.5">
        <span className="pt-[2px]">{input}</span>
        <span className="min-w-0">
          <span className="block text-base font-medium text-ink">{label}</span>
          <span className="block text-sm leading-snug text-muted">{description}</span>
        </span>
      </label>
    );
  }
  return (
    <label
      className={cx(
        "press inline-flex h-[28px] cursor-pointer select-none items-center gap-1.5 rounded-[6px] border px-2 text-sm",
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

/* ====================================================================== toggle */

/**
 * An on/off switch for a setting that takes effect the moment it is thrown.
 *
 * A checkbox says "this will be true when you submit". A setting has no submit — it saves
 * itself — so the control should read as a *state*, not as a pending intention. Hence a
 * switch, and hence the colour: green with a tick when the thing is on, red with a cross
 * when it is off. That pairing comes from the operator's own reference image; what is
 * adapted is everything else, so it belongs to this app rather than to iOS — the ledger's
 * own `--c-good`/`--c-bad`, a 1px rule like every other control, the same 120ms `press`
 * timing, no gloss and no bounce.
 *
 * The glyph is the point of the colour pairing. Roughly one man in twelve cannot separate
 * this green from this red, so the tick and the cross carry the meaning and the colour
 * merely agrees with them.
 *
 * It replaces an earlier accent-on-grey switch that nothing had adopted: with no glyph and
 * no colour distinction, its only signal was knob position, which is the one thing a settings
 * page cannot afford to have misread.
 *
 * `pending` is a real state, not a cosmetic one: while a save is in flight the switch shows
 * the value it is *moving to*, dims, and stops accepting input. If the save fails the caller
 * puts the old value back, and because this component is controlled, that is all it takes.
 */
export function Toggle({
  checked,
  onChange,
  disabled,
  pending,
  label,
  size = "md",
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  disabled?: boolean;
  pending?: boolean;
  /** Screen-reader name. Required — a switch with no name is a switch nobody can use. */
  label: string;
  size?: "sm" | "md";
}) {
  const locked = disabled || pending;
  const track = size === "sm" ? "h-[20px] w-[36px]" : "h-[24px] w-[44px]";
  const knob = size === "sm" ? "size-[14px]" : "size-[18px]";
  const travel = size === "sm" ? "translate-x-[16px]" : "translate-x-[20px]";
  const glyph = size === "sm" ? 9 : 11;

  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      aria-busy={pending || undefined}
      disabled={locked}
      onClick={() => !locked && onChange(!checked)}
      className={cx(
        "relative inline-flex shrink-0 items-center rounded-full border",
        "transition-[background-color,border-color,opacity] duration-150 ease-out",
        track,
        checked ? "border-good bg-good" : "border-bad bg-bad",
        locked ? "cursor-not-allowed opacity-55" : "cursor-pointer",
      )}
    >
      {/* The glyphs sit in the track, on the side the knob is not covering. */}
      <span
        className={cx(
          "pointer-events-none absolute inset-y-0 flex items-center transition-opacity duration-150",
          checked ? "left-[6px] opacity-100" : "left-[6px] opacity-0",
        )}
        aria-hidden="true"
      >
        <Icon.Check size={glyph} strokeWidth={3} className="text-good-ink" />
      </span>
      <span
        className={cx(
          "pointer-events-none absolute inset-y-0 flex items-center transition-opacity duration-150",
          checked ? "right-[6px] opacity-0" : "right-[6px] opacity-100",
        )}
        aria-hidden="true"
      >
        <Icon.X size={glyph} strokeWidth={3} className="text-bad-ink" />
      </span>

      <span
        className={cx(
          "pointer-events-none relative ml-[2px] rounded-full bg-raised shadow-[0_1px_2px_rgba(16,26,20,0.35)]",
          "transition-transform duration-150 ease-out",
          knob,
          checked ? travel : "translate-x-0",
        )}
      />
    </button>
  );
}

/* ==================================================================== dropdown */

/** Close on outside click or Escape. Shared by every floating thing. */
/**
 * Overlays are a stack, and Escape closes the top one.
 *
 * Every drawer, modal and dialog used to attach its own unstacked `window` listener, so one
 * Escape fired all of them: dismissing the command palette also closed the drawer behind it,
 * discarding whatever was in it — a fetched login code, a half-typed note. A layer only
 * closes when it is the one on top.
 */
const overlayStack: Array<() => void> = [];

function useDismissable(
  open: boolean,
  close: () => void,
  box: React.RefObject<HTMLElement | null>,
  /** A second element that also counts as "inside" — a menu rendered through a portal is
   *  not a DOM descendant of its trigger, so without this every click on a menu item reads
   *  as an outside click and closes the menu before it can act. */
  also?: React.RefObject<HTMLElement | null>,
  /** What a press outside does, when it differs from Escape: a menu hands focus back to its
   *  trigger on Escape, but a press elsewhere has put the focus where the person wanted it. */
  outside: () => void = close,
) {
  useEffect(() => {
    if (!open) return;
    const onDown = (event: MouseEvent) => {
      const target = event.target as Node;
      const inside =
        (box.current?.contains(target) ?? false) || (also?.current?.contains(target) ?? false);
      if (!inside) outside();
    };
    const layer = () => close();
    overlayStack.push(layer);
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      if (overlayStack[overlayStack.length - 1] !== layer) return;
      event.stopPropagation();
      close();
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
      const at = overlayStack.lastIndexOf(layer);
      if (at !== -1) overlayStack.splice(at, 1);
    };
  }, [open, close, box, also, outside]);
}

/**
 * A popover anchored to its trigger. Closes on outside click, Escape, or a choice.
 *
 * `side` matters more than it looks: the shell clips everything that leaves the window, so
 * a trigger sitting at the bottom of the sidebar opens a panel nobody can see. Anchored
 * upward, it opens into the space that actually exists.
 *
 * **A menu is worked from the keyboard (§252).** It said `role="menu"` and held plain buttons,
 * so a screen reader was promised arrow keys that did nothing, and — portalled to the end of the
 * page — the menu was not even the next thing Tab reached. Now: opening focuses the first item
 * (ArrowUp on the trigger, the last); ↑ ↓ Home End and a typed letter move between items;
 * Escape, Tab or a choice hand the focus back to the trigger, and a press elsewhere leaves it
 * where the press put it. The trigger is told `aria-haspopup` and `aria-expanded`, and ↓ or ↑
 * on it opens the menu. A dropdown that is not a menu — a panel of notices, a list of accounts
 * — passes `menu={false}` and a `label`: it is a dialog, and opening it puts the focus inside
 * it, so the next Tab walks its contents instead of skipping past them.
 */
export function Dropdown({
  trigger,
  children,
  align = "right",
  side = "bottom",
  width = 260,
  menu = true,
  label,
}: {
  trigger: (props: { open: boolean; toggle: () => void }) => ReactNode;
  children: (close: () => void) => ReactNode;
  align?: "left" | "right";
  side?: "bottom" | "top";
  width?: number;
  /** `false` for a panel that holds something other than menu items. */
  menu?: boolean;
  /** What the panel is, for a screen reader. Needed when `menu` is false. */
  label?: string;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  /** Where the focus was when the menu opened: the trigger, almost always. */
  const opener = useRef<HTMLElement | null>(null);
  /** Hand the focus back to `opener` when the menu closes. Not after a press elsewhere. */
  const restore = useRef(false);
  /** Which item takes the focus when the menu appears. */
  const start = useRef<"first" | "last">("first");

  const openMenu = useCallback((from: "first" | "last") => {
    opener.current = document.activeElement as HTMLElement | null;
    start.current = from;
    setOpen(true);
  }, []);
  const close = useCallback(() => {
    restore.current = true;
    setOpen(false);
  }, []);
  const dismiss = useCallback(() => {
    restore.current = false;
    setOpen(false);
  }, []);
  useDismissable(open, close, box, panel, dismiss);

  // Fixed coordinates rather than `absolute`, because the menu is portalled to <body>.
  //
  // This is the whole fix. The menu used to be an absolutely-positioned child of its
  // trigger, so any ancestor with `overflow-hidden` clipped it — and the account cards on
  // the Telegram accounts page carry exactly that, to keep the stat strip inside their
  // rounded corners. The menu was rendering correctly and being cut to nothing. Portalling
  // it puts it outside every one of those clipping contexts, and positioning it against the
  // trigger's own rect lets it flip and clamp instead of opening off-screen.
  const [at, setAt] = useState<{ top: number; left: number } | null>(null);

  useLayoutEffect(() => {
    if (!open) {
      setAt(null);
      return;
    }
    const place = () => {
      const anchor = box.current?.getBoundingClientRect();
      if (!anchor) return;
      const height = panel.current?.offsetHeight ?? 0;
      const GAP = 6;
      const EDGE = 8;
      const below = window.innerHeight - anchor.bottom;
      const above = anchor.top;

      // Honour `side`, but never open into a space that is not there.
      let placement = side;
      if (side === "bottom" && height && below < height + GAP + EDGE && above > below) {
        placement = "top";
      } else if (side === "top" && height && above < height + GAP + EDGE && below > above) {
        placement = "bottom";
      }

      const top =
        placement === "top"
          ? Math.max(EDGE, anchor.top - height - GAP)
          : Math.min(anchor.bottom + GAP, window.innerHeight - height - EDGE);
      const wanted = align === "right" ? anchor.right - width : anchor.left;
      const left = Math.min(Math.max(EDGE, wanted), Math.max(EDGE, window.innerWidth - width - EDGE));
      setAt({ top, left });
    };

    place();
    // `true` for capture: the rail, the page body and every table scroll in their own boxes,
    // and a menu pinned to the viewport must follow its trigger through all of them.
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => {
      window.removeEventListener("scroll", place, true);
      window.removeEventListener("resize", place);
    };
  }, [open, align, side, width]);

  // The trigger belongs to the caller; what it opens, and whether it is open, is this
  // component's to say.
  useLayoutEffect(() => {
    const button = box.current?.querySelector<HTMLElement>("button, [href], [tabindex]");
    if (!button) return;
    button.setAttribute("aria-haspopup", menu ? "menu" : "dialog");
    button.setAttribute("aria-expanded", String(open));
  });

  // The focus goes in once the panel is placed and visible, and comes back when it closes.
  const placed = !!at;
  useEffect(() => {
    if (!open || !placed) return;
    const node = panel.current;
    if (!node) return;
    const list = items(node);
    const first = menu ? (start.current === "last" ? list[list.length - 1] : list[0]) : null;
    (first ?? node).focus({ preventScroll: true });
  }, [open, placed, menu]);
  useEffect(() => {
    if (open) return;
    const back = opener.current;
    // Only into a page that has lost its focus with the menu: an item that opened a dialog
    // has already put the focus where it belongs.
    if (restore.current && back?.isConnected) {
      const active = document.activeElement;
      if (!active || active === document.body) back.focus({ preventScroll: true });
    }
    restore.current = false;
  }, [open]);

  const onTriggerKey = (event: React.KeyboardEvent) => {
    if (open || !menu) return;
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    if (panel.current?.contains(event.target as Node)) return;
    event.preventDefault();
    openMenu(event.key === "ArrowUp" ? "last" : "first");
  };

  const onPanelKey = (event: React.KeyboardEvent) => {
    if (event.key === "Tab") {
      // Out of the menu, back to where it came from — not on to whatever follows the portal
      // at the very end of the page.
      event.preventDefault();
      close();
      return;
    }
    if (!menu) return;
    const list = items(event.currentTarget as HTMLElement);
    if (!list.length) return;
    const here = list.indexOf(document.activeElement as HTMLElement);
    let next: HTMLElement | undefined;
    if (event.key === "ArrowDown") next = list[(here + 1) % list.length];
    else if (event.key === "ArrowUp") next = list[(here - 1 + list.length) % list.length];
    else if (event.key === "Home") next = list[0];
    else if (event.key === "End") next = list[list.length - 1];
    else if (event.key.length === 1 && /\S/.test(event.key) && !event.ctrlKey && !event.metaKey && !event.altKey) {
      // A typed letter goes to the next item that starts with it.
      const letter = event.key.toLowerCase();
      const order = [...list.slice(here + 1), ...list.slice(0, here + 1)];
      next = order.find((item) => item.textContent?.trim().toLowerCase().startsWith(letter));
    }
    if (!next) return;
    event.preventDefault();
    next.focus();
  };

  return (
    <div ref={box} className="relative" onKeyDown={onTriggerKey}>
      {trigger({
        open,
        toggle: () => (open ? close() : openMenu("first")),
      })}
      {open &&
        createPortal(
          <div
            ref={panel}
            role={menu ? "menu" : "dialog"}
            aria-label={label}
            tabIndex={-1}
            onKeyDown={onPanelKey}
            className={cx("pop pop-in fixed z-[100] overflow-hidden outline-none")}
            // Rendered before it is measured, so the first paint would otherwise flash at the
            // wrong corner. Hidden for that one frame, never display:none — a menu with no box
            // has no height to measure.
            style={{ width, top: at?.top ?? 0, left: at?.left ?? 0, visibility: at ? "visible" : "hidden" }}
          >
            {children(close)}
          </div>,
          document.body,
        )}
    </div>
  );
}

/** The items of a menu, in order: disabled ones too, because a disabled item is still read. */
function items(node: HTMLElement): HTMLElement[] {
  return Array.from(node.querySelectorAll<HTMLElement>('[role="menuitem"], [role="menuitemcheckbox"]'));
}

/** A controlled popover: the caller owns `open`. For filter panels and column menus. */
export function Popover({
  open,
  onClose,
  anchor,
  children,
  align = "left",
  side = "bottom",
  width = 300,
  className,
}: {
  open: boolean;
  onClose: () => void;
  anchor: ReactNode;
  children: ReactNode;
  align?: "left" | "right";
  side?: "bottom" | "top";
  width?: number | string;
  className?: string;
}) {
  const box = useRef<HTMLDivElement>(null);
  useDismissable(open, onClose, box);
  return (
    <div ref={box} className={cx("relative", className)}>
      {anchor}
      {open && (
        <div
          className={cx(
            "pop pop-in absolute z-50",
            align === "right" ? "right-0" : "left-0",
            side === "top" ? "bottom-full mb-1.5 origin-bottom" : "top-full mt-1.5",
          )}
          style={{ width }}
        >
          {children}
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
  disabled,
  right,
  active,
  checked,
  title,
}: {
  icon?: ReactNode;
  children: ReactNode;
  onClick?: () => void;
  tone?: "danger";
  disabled?: boolean;
  right?: ReactNode;
  active?: boolean;
  /** An item that switches something on and off: given, it is a `menuitemcheckbox` and says
   *  whether it is on, rather than leaving the tick beside it to say so. */
  checked?: boolean;
  /** The sentence a two-word item cannot carry. *Frozen or banned* is the label; "Telegram or
   *  the buyer shut it" is why you would pick it, and the drawer has room to say so where a
   *  menu does not. */
  title?: string;
}) {
  /* Disabled with `aria-disabled`, not `disabled`: a disabled item is still an item of the menu
     (reached by the keyboard, read out, its reason in the tooltip), it just does nothing. The
     `title` is why — a menu item's title is almost always the reason it is disabled.
     `tabIndex={-1}`: the arrows move between items (`Dropdown`), not Tab. The focus is a fill
     with the outline drawn inside, because the menu clips anything drawn outside its items. */
  return (
    <Tooltip tip={title} side="right">
      <button
        type="button"
        role={checked === undefined ? "menuitem" : "menuitemcheckbox"}
        aria-checked={checked}
        tabIndex={-1}
        onClick={
          disabled
            ? (event) => {
                event.preventDefault();
                event.stopPropagation();
              }
            : onClick
        }
        aria-disabled={disabled || undefined}
        className={cx(
          "press flex w-full items-center gap-2.5 px-2.5 py-[7px] text-left text-base focus-visible:-outline-offset-2",
          tone === "danger"
            ? "text-bad hover:bg-bad-soft focus-visible:bg-bad-soft"
            : "text-ink hover:bg-sunken focus-visible:bg-sunken",
          active && "bg-accent-soft text-accent",
        )}
      >
        {icon && <span className={cx("shrink-0", active ? "text-accent" : "text-faint")}>{icon}</span>}
        <span className="min-w-0 flex-1 truncate">{children}</span>
        {right && <span className="shrink-0 text-faint">{right}</span>}
      </button>
    </Tooltip>
  );
}

/** A heading over some items. Seen, not read: a menu holds items, and each item names itself. */
export function MenuLabel({ children }: { children: ReactNode }) {
  return (
    <p aria-hidden="true" className="px-2.5 pb-1 pt-2 text-xs font-semibold uppercase tracking-[0.06em] text-faint">
      {children}
    </p>
  );
}

export function MenuDivider() {
  return <div role="separator" className="my-1 border-t border-line" />;
}

/* ===================================================================== dialogs */

// Both overlays are portalled to <body>, for the reason `Dropdown` already is: rendered in
// place, a `position: fixed` scrim is positioned and clipped by whatever ancestor happens to
// carry a transform, a filter or `overflow: hidden` — and every panel on these pages animates
// in with a transform (`.rise`). Found on 2026-09-05 when the account page's claim dialog
// opened inside its own card and was never seen.

/** Is anything overlaying the page — a modal, a drawer, a menu?
 *
 *  Read by the data table, whose hotkeys listen on `window` and therefore fired straight
 *  through an open dialog: Enter in a drawer also opened the row under the table's cursor,
 *  and the arrow keys moved a selection nobody could see. A component that listens globally
 *  has to ask globally whether it is still the thing being typed at.
 */
export function anOverlayIsOpen(): boolean {
  return overlayStack.length > 0;
}

//: Everything a person can reach with Tab. Used to keep focus inside an open overlay.
const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), ' +
  'textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

function useDismiss(onClose: () => void) {
  const box = useRef<HTMLDivElement | null>(null);

  /* The newest `onClose`, read when it is needed rather than subscribed to.
   *
   * The effect below used to depend on `onClose`, and 56 callers pass an arrow written inline —
   * a new function on every render of the page behind the overlay. Inventory re-renders every
   * 1.2s while anything is live, so every 1.2s the sell dialog tore its overlay down and set it
   * up again: it handed focus back, took a fresh "previously" from *inside* itself, and moved
   * focus to its first control — the ✕. Typing the buyer's name into the confirmation lost the
   * field mid-word. The layer, the listeners and the focus belong to the overlay's lifetime, not
   * to its renders. */
  const closeRef = useRef(onClose);
  useLayoutEffect(() => {
    closeRef.current = onClose;
  });

  /* Where focus was before this opened, so it can be put back — read during the first render.
   *
   * By the time an effect runs, React has already applied any `autoFocus` inside the overlay,
   * so "the element that had focus" was the overlay's own field, which is about to be removed:
   * closing a type-to-confirm dialog dropped focus on <body> and the next Tab started again from
   * the top of the page. Without a return at all, a keyboard user loses their place every time. */
  const [opener] = useState(() =>
    typeof document === "undefined" ? null : (document.activeElement as HTMLElement | null),
  );

  useEffect(() => {
    const node = box.current;
    const layer = () => closeRef.current();
    overlayStack.push(layer);

    const inside = () =>
      Array.from(node?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? []).filter(
        (element) => element.offsetParent !== null || element === document.activeElement,
      );

    // Move into the overlay — unless a control inside it has already taken focus. A
    // type-to-confirm field carries `autoFocus` because the next thing anyone does in that dialog
    // is type the phrase; moving focus on to the first control (the ✕) overrode it, and every
    // destructive confirmation cost a click into the box first. `aria-modal` tells a screen reader
    // the rest of the page is inert; this makes it true for the keyboard as well.
    if (!node?.contains(document.activeElement)) {
      (inside()[0] ?? node)?.focus?.();
    }

    const onKey = (event: KeyboardEvent) => {
      if (overlayStack[overlayStack.length - 1] !== layer) return; // not the top layer
      if (event.key === "Escape") {
        event.stopPropagation();
        closeRef.current();
        return;
      }
      if (event.key !== "Tab") return;
      const items = inside();
      if (items.length === 0) {
        event.preventDefault();
        return;
      }
      const edge = event.shiftKey ? items[0] : items[items.length - 1];
      const wrapTo = event.shiftKey ? items[items.length - 1] : items[0];
      const active = document.activeElement;
      if (active === edge || !node?.contains(active as Node)) {
        event.preventDefault();
        wrapTo.focus();
      }
    };

    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      const at = overlayStack.lastIndexOf(layer);
      if (at !== -1) overlayStack.splice(at, 1);
      // Only when the overlay is really leaving. React's development mode rehearses every
      // effect — cleanup, then set-up again — with the overlay still on screen and its field
      // still focused; handing focus back then would move it out of the field for good. A real
      // close removes the overlay's DOM before this runs.
      const leaving = !node?.isConnected;
      if (leaving && opener?.isConnected) opener.focus?.();
    };
  }, [opener]);

  return box;
}

export function Modal({
  title,
  subtitle,
  onClose,
  onMinimize,
  onFullscreen,
  isFullscreen,
  head,
  children,
  footer,
  width = "md",
  icon,
  bodyClassName,
  tone,
}: {
  title: string;
  subtitle?: ReactNode;
  onClose: () => void;
  /** Put it away without ending it.
   *
   *  For a dialog that is **watching** rather than asking — the run console. Closing one of
   *  those has always been safe (the run carries on either way), but it does not read as safe,
   *  so an operator with something live on screen leaves it open and cannot use the page
   *  underneath. Minimising says out loud what closing only implied. */
  onMinimize?: () => void;
  onFullscreen?: () => void;
  isFullscreen?: boolean;
  /** Drawn full width under the title, above the scrolling body. For the one line that has to
   *  stay put while the body moves — a progress bar over a list that scrolls past it. */
  head?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  width?: "sm" | "md" | "lg" | "xl" | "2xl" | "3xl" | "full";
  icon?: ReactNode;
  bodyClassName?: string;
  tone?: "danger";
}) {
  const box = useDismiss(onClose);
  const max = {
    sm: "max-w-sm",
    md: "max-w-lg",
    lg: "max-w-2xl",
    xl: "max-w-4xl",
    "2xl": "max-w-5xl",
    "3xl": "max-w-6xl",
    full: "max-w-[96vw]",
  }[width];

  return createPortal(
    <div
      className="scrim-in fixed inset-0 z-50 flex items-center justify-center p-2 sm:p-4"
      style={{ background: "var(--scrim)" }}
      onClick={onClose}
    >
      <div
        ref={box}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabIndex={-1}
        onClick={(event) => event.stopPropagation()}
        className={cx(
          "float dialog-in flex w-full flex-col overflow-hidden mx-auto transition-all duration-200",
          isFullscreen
            ? "fixed inset-1 sm:inset-4 z-50 h-[calc(100vh-8px)] sm:h-[calc(100vh-32px)] max-h-none max-w-none rounded-[14px] sm:rounded-[16px] shadow-2xl"
            : cx("max-h-[96vh] sm:max-h-[90vh] md:max-h-[88vh]", max),
        )}
      >
        <div className="flex shrink-0 items-start justify-between gap-2 sm:gap-4 border-b border-line px-3 py-2.5 sm:px-4 sm:py-3.5">
          <div className="flex min-w-0 items-start gap-2.5 sm:gap-3">
            {icon && (
              <span
                className={cx(
                  "mt-0.5 flex h-7 w-7 sm:h-8 sm:w-8 shrink-0 items-center justify-center rounded-[7px]",
                  tone === "danger" ? "bg-bad-soft text-bad" : "bg-accent-soft text-accent",
                )}
              >
                {icon}
              </span>
            )}
            <div className="min-w-0 flex-1">
              <h2 className="text-sm sm:text-md font-semibold leading-tight text-ink line-clamp-1 sm:line-clamp-none">{title}</h2>
              {subtitle && (
                <p className="mt-0.5 sm:mt-1 text-xs sm:text-sm leading-snug text-muted line-clamp-1 sm:line-clamp-none">{subtitle}</p>
              )}
            </div>
          </div>
          <span className="-mr-1 -mt-0.5 flex shrink-0 items-center gap-0.5 sm:gap-1">
            {onMinimize && (
              <IconButton
                label="Minimize"
                title="Minimize dialog"
                onClick={onMinimize}
              >
                <Icon.Minus size={14} {...ICON} />
              </IconButton>
            )}
            {onFullscreen && (
              <IconButton
                label={isFullscreen ? "Exit Fullscreen" : "Fullscreen View"}
                title={isFullscreen ? "Exit Fullscreen" : "Fullscreen View"}
                onClick={onFullscreen}
              >
                {isFullscreen ? (
                  <Icon.ExitFullscreen size={13} {...ICON} />
                ) : (
                  <Icon.Fullscreen size={13} {...ICON} />
                )}
              </IconButton>
            )}
            <IconButton label="Close" onClick={onClose}>
              <Icon.X size={14} {...ICON} />
            </IconButton>
          </span>
        </div>

        {head && <div className="shrink-0 border-b border-line px-3 py-1.5 sm:px-4 sm:py-2">{head}</div>}

        <div className={cx("scroll-area min-h-0 flex-1", bodyClassName ?? "px-3 py-2.5 sm:px-4 sm:py-3.5")}>
          {children}
        </div>

        {footer && (
          <div className="flex shrink-0 items-center justify-end gap-2 border-t border-line bg-sunken px-3 py-2 sm:px-4 sm:py-2.5 flex-wrap">
            {footer}
          </div>
        )}
      </div>
    </div>,
    document.body,
  );
}

export function Drawer({
  title,
  subtitle,
  onClose,
  children,
  footer,
  width = "max-w-xl",
  icon,
  header,
  bodyRef,
  bodyClassName,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  width?: string;
  icon?: ReactNode;
  /** Controls drawn beside the close button. */
  header?: ReactNode;
  /** The scrolling body, for a caller that needs to drive it — a chat that opens at the
   *  bottom and keeps its place while older messages load in above. */
  bodyRef?: React.Ref<HTMLDivElement>;
  bodyClassName?: string;
}) {
  const box = useDismiss(onClose);
  return createPortal(
    <div
      className="scrim-in fixed inset-0 z-40 flex justify-end"
      style={{ background: "var(--scrim)" }}
      onClick={onClose}
    >
      <aside
        ref={box}
        role="dialog"
        aria-modal="true"
        aria-label={typeof title === "string" ? title : undefined}
        tabIndex={-1}
        onClick={(event) => event.stopPropagation()}
        className={cx(
          "drawer-in flex h-full w-full max-w-full sm:max-w-xl flex-col border-l border-line bg-surface shadow-2xl",
          width,
        )}
      >
        <div className="flex shrink-0 items-start justify-between gap-3 border-b border-line px-4 py-3">
          <div className="flex min-w-0 items-start gap-3">
            {icon && (
              <span className="mt-px flex h-8 w-8 shrink-0 items-center justify-center rounded-[7px] bg-accent-soft text-accent">
                {icon}
              </span>
            )}
            <div className="min-w-0">
              <h2 className="truncate text-md font-semibold leading-tight text-ink">{title}</h2>
              {subtitle && <div className="mt-0.5 text-sm text-muted">{subtitle}</div>}
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-1">
            {header}
            <IconButton label="Close" onClick={onClose} className="-mr-1">
              <Icon.X size={14} {...ICON} />
            </IconButton>
          </div>
        </div>
        <div ref={bodyRef} className={cx("scroll-area min-h-0 flex-1", bodyClassName ?? "p-4")}>
          {children}
        </div>
        {footer && (
          <div className="flex shrink-0 items-center justify-end gap-2 border-t border-line bg-sunken px-4 py-2.5">
            {footer}
          </div>
        )}
      </aside>
    </div>,
    document.body,
  );
}

/**
 * The confirmation dialog.
 *
 * The browser's own `confirm()` is never used: it cannot say which accounts, cannot colour
 * the destructive choice, and on Windows it steals focus from the whole window. When the
 * thing being confirmed destroys something, `phrase` demands it be typed out — a reflex
 * click cannot get past that.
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
  disabled,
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
  disabled?: boolean;
}) {
  const [typed, setTyped] = useState("");
  const inputId = useId();
  const blocked = !!phrase && typed.trim() !== phrase;

  return (
    <Modal
      width="sm"
      title={title}
      tone={tone === "danger" ? "danger" : undefined}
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
            disabled={blocked || !!disabled}
            onClick={onConfirm}
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="text-base leading-relaxed text-ink">{body}</div>
      {phrase && (
        <div className="mt-3">
          <label htmlFor={inputId} className="mb-1 block text-sm font-medium text-muted">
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
/** A wait, in the units a person would say it in.
 *
 *  TG-Lion's window is 64,800 seconds. Printed as minutes that is "1080 min", which is
 *  arithmetic rather than an answer — nobody holds eighteen hours in their head as a
 *  four-digit number of minutes. Seconds below a minute, minutes below an hour, then hours,
 *  then days, and never a decimal point where a whole unit will do. */
export function humanWindow(seconds: number): string {
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) {
    const minutes = Math.round(seconds / 60);
    return `${minutes} min`;
  }
  if (seconds < 86_400) {
    const hours = seconds / 3600;
    const rounded = Math.round(hours * 10) / 10;
    const shown = Number.isInteger(rounded) ? rounded : rounded.toFixed(1);
    return `${shown} ${rounded === 1 ? "hour" : "hours"}`;
  }
  const days = seconds / 86_400;
  const rounded = Math.round(days * 10) / 10;
  const shown = Number.isInteger(rounded) ? rounded : rounded.toFixed(1);
  return `${shown} ${rounded === 1 ? "day" : "days"}`;
}

/** Save a same-origin URL as a file, under the name the server gives it. An anchor rather
 *  than `window.open`: no blank tab left behind, and the session cookie travels with it. */
export function downloadFile(url: string): void {
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = "";
  anchor.rel = "noopener";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
}

/* The screen clock (§254). What a screen draws while it is opening is the screen; what changes
   after that is news, and may move. Charts ask it (`useRedraw` in charts.tsx); the shell winds
   it on every change of screen, during its own render, so no chart of the new screen can ask
   before it has been wound. */
let screenOpenedAt = typeof performance === "undefined" ? 0 : performance.now();
const OPENING_MS = 1500;

/** The shell calls this when the route moves to another screen. */
export function markScreenOpened(): void {
  screenOpenedAt = performance.now();
}

/** Is the current screen still opening? */
export function screenOpening(): boolean {
  return performance.now() - screenOpenedAt < OPENING_MS;
}

/** Which items of a live list turned up while it was on screen (§254).
 *
 *  A new price move in the feed, a pair the import has just finished, a verdict that has just
 *  come in: those have an entrance, because each is news. The list as it stood when the page
 *  opened does not — that is the page opening — so the keys present at the first sight of the
 *  list (once `ready`: a list still loading has not been seen yet) are drawn still for good. An
 *  item's `rise` class goes on at its first render and stays, so it plays once, on arrival. */
export function useArrivals(keys: readonly string[], ready = true): (key: string) => boolean {
  const first = useRef<Set<string> | null>(null);
  if (ready && first.current === null) first.current = new Set(keys);
  return (key) => first.current !== null && !first.current.has(key);
}

export function useTicker(ms = 30_000) {
  const [, setTick] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setTick((value) => value + 1), ms);
    return () => clearInterval(timer);
  }, [ms]);
}

/** Is the keyboard focus inside something that types? A shortcut must never eat a key
 *  someone is typing into a field. */
export function isTypingTarget(target: EventTarget | null): boolean {
  const element = target as HTMLElement | null;
  if (!element) return false;
  const tag = element.tagName;
  return (
    tag === "INPUT" ||
    tag === "TEXTAREA" ||
    tag === "SELECT" ||
    element.isContentEditable === true
  );
}

/**
 * A global key. `combo` is "ctrl+k", "/", "?", "escape" — modifiers in any order.
 * Ignored while typing unless `always` is set (Escape usually wants that).
 */
export function useHotkey(
  combo: string,
  handler: (event: KeyboardEvent) => void,
  options: { always?: boolean; enabled?: boolean } = {},
) {
  const saved = useRef(handler);
  saved.current = handler;
  const { always = false, enabled = true } = options;
  useEffect(() => {
    if (!enabled) return;
    const parts = combo.toLowerCase().split("+");
    const key = parts[parts.length - 1];
    const wantCtrl = parts.includes("ctrl") || parts.includes("cmd") || parts.includes("mod");
    const wantShift = parts.includes("shift");
    const onKey = (event: KeyboardEvent) => {
      const pressed = event.key.toLowerCase();
      if (pressed !== key && !(key === "escape" && pressed === "esc")) return;
      if (wantCtrl !== (event.ctrlKey || event.metaKey)) return;
      if (wantShift && !event.shiftKey) return;
      if (!always && !wantCtrl && isTypingTarget(event.target)) return;
      saved.current(event);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [combo, always, enabled]);
}
