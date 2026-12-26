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

import { buttonLook, type ButtonVariant } from "./buttonLook";
import { countryName, isoLabel } from "./countries";
import { cx } from "./cx";
import { writeClipboard, type ClipboardWriter } from "./clipboard";
import { outsidePress } from "./outsidePress";
import { OverlayStack, layerFor } from "./overlayStack";
import { Flag } from "./flag";
import { momentLabel } from "./format";
import * as Icon from "./icons";
import { ICON } from "./icons";
import { MarkLoader } from "./motion";
import { Tooltip } from "./tooltip";
import { nextThumb, type Thumb } from "./segmentThumb";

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
  lead,
  actions,
  tools,
  tourId,
}: {
  title?: ReactNode;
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
      <div className="flex min-h-12 flex-wrap items-center justify-between gap-x-3 gap-y-1.5 px-3 py-1.5 sm:px-4">
        <div className="flex min-w-0 flex-1 items-center gap-3">
          {global.mobileNav && (
            <IconButton
              label="Open navigation"
              onClick={global.mobileNav.toggle}
              aria-expanded={global.mobileNav.open}
              className="shrink-0 lg:hidden"
            >
              <Icon.Menu {...ICON} />
            </IconButton>
          )}
          {typeof title === "string" ? (
            <h1 className="shrink-0 font-display text-lg font-extrabold tracking-tight text-ink">{title}</h1>
          ) : (
            title
          )}
          {lead}
          {global.lead}
        </div>
        <div className="flex shrink-0 flex-wrap items-center justify-end gap-1.5">
          {actions}
          {global.trail && (
            <>
              {actions && <span aria-hidden="true" className="mx-1.5 h-5 w-px bg-line" />}
              {global.trail}
            </>
          )}
        </div>
      </div>
      {tools && (
        <div className="scroll-x flex items-center gap-1.5 overflow-x-auto border-t border-line bg-sunken px-3 py-1.5 sm:px-4">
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
        flush ? "p-0" : "p-3 sm:p-4",
        className,
      )}
    >
      {children}
    </div>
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
  meta,
  flush,
  icon,
  actions,
  footer,
  children,
  className,
  bodyClassName,
  fill,
  scroll,
  tourId,
  ...state
}: PanelState & {
  title?: ReactNode;
  /** What the panel is for, in a sentence. Shown as the title's tooltip, never on the page. */
  hint?: ReactNode;
  /** A short fact drawn inline after the title: a count, an age ("4 of 6 done", "3 m ago"). */
  meta?: ReactNode;
  /** Meet the frame: no radius, border or shadow. The hairline under the header stays. */
  flush?: boolean;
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
        flush ? "bg-surface" : "panel",
        "flex min-w-0 flex-col overflow-hidden",
        fill && "h-full min-h-0",
        className,
      )}
    >
      {(title || actions) && (
        <div className="flex min-h-10 shrink-0 flex-wrap items-center justify-between gap-3 border-b border-line px-3.5 py-1.5">
          <div className="flex min-w-0 items-center gap-2">
            {icon && <span className="shrink-0 text-faint [&_svg]:size-4">{icon}</span>}
            {/* The heading gives way last: the meta beside it shrinks first. */}
            {title && (
              <Tooltip
                tip={hint ?? (typeof title === "string" ? title : undefined)}
                whenClipped={!hint}
              >
                <h2 className="shrink-[0.001] truncate text-base font-semibold text-ink">{title}</h2>
              </Tooltip>
            )}
            {state.busy && !state.loading && (
              <Icon.Spinner
                size={12}
                {...ICON}
                className="shrink-0 animate-spin text-faint"
                aria-label="Refreshing"
              />
            )}
            {meta && <span className="min-w-0 truncate text-xs text-faint">{meta}</span>}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-1">{actions}</div>}
        </div>
      )}

      <div
        className={cx(
          "min-h-0 flex-1",
          (fill || scroll) && "scroll-area",
          bodyClassName ?? "p-3.5",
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
        <div className="shrink-0 border-t border-line bg-sunken px-3.5 py-2 text-xs text-muted">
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
                    "rounded-control px-1.5 text-xs font-semibold tabular-nums",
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

  /* A tile is a ledger entry: a sentence-case caption, and under it the figure in the mono
     at display size, because the figure is the whole point of the tile. The icon sits plain
     in the tone's ink. */
  const body = (
    <>
      <div className="flex items-start justify-between gap-2">
        <span className="truncate text-sm font-medium text-muted">
          {label}
        </span>
        {icon && (
          <span className={cx("shrink-0 pt-px [&_svg]:size-4", tone === "neutral" ? "text-faint" : toneText)}>
            {icon}
          </span>
        )}
      </div>

      {loading ? (
        <div className="mt-2 h-6 w-20 rounded-control shimmer" />
      ) : (
        <div className="mt-1.5 flex items-baseline gap-1.5">
          <p className={cx("font-mono text-2xl font-medium leading-none tabular-nums", toneText)}>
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
  const base = "panel relative flex flex-col px-3 py-3 text-left";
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
          active ? "stat-active border-accent-line" : "hover:border-line-strong hover:bg-sunken",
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
        "flex items-start gap-2 rounded-control text-sm",
        compact ? "px-2.5 py-1.5" : "px-3 py-2",
        styles,
        className,
      )}
    >
      <span className="mt-px shrink-0 [&_svg]:size-3.5">{glyph}</span>
      <div className="min-w-0 flex-1 leading-snug">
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
          className="inline-flex h-[26px] items-center gap-1 rounded-control border border-accent-line bg-accent-soft pl-2.5 pr-1 text-sm text-accent"
        >
          {chip.label && <span>{chip.label}</span>}
          <span className="font-semibold">{chip.value}</span>
          <button
            type="button"
            onClick={chip.onRemove}
            aria-label={`Remove the ${chip.label || chip.value} filter`}
            className="press rounded-control p-0.5 opacity-70 hover:bg-accent-line hover:opacity-100"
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
          className="press inline-flex h-[26px] items-center gap-1 rounded-control px-2 text-sm text-muted hover:text-bad"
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
            "flex h-[26px] w-[26px] shrink-0 items-center justify-center rounded-control font-mono text-2xs font-semibold",
            TONES[tone],
          )}
        >
          {typeof mark === "string" ? mark.toUpperCase() : mark}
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

/** Write to the clipboard and say so for a moment — that it worked, or that it did not. */
export function useCopy(timeout = 1400, write?: ClipboardWriter) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  const copy = (value: string) => {
    void writeClipboard(value, write).then((ok) => {
      setState(ok ? "copied" : "failed");
      setTimeout(() => setState("idle"), ok ? timeout : timeout * 2);
    });
  };
  return { copied: state === "copied", failed: state === "failed", copy };
}

/** A small copy control that confirms itself. */
export function CopyButton({
  value,
  label = "Copy",
  size = "sm",
  className,
  children,
  write,
}: {
  value: string;
  label?: string;
  size?: "sm" | "md";
  className?: string;
  children?: ReactNode;
  /** Where the text goes, when not the browser's clipboard alone. */
  write?: ClipboardWriter;
}) {
  const { copied, failed, copy } = useCopy(1400, write);
  if (children) {
    return (
      <Button
        size={size}
        active={copied}
        className={cx(failed && "text-bad", className)}
        onClick={(event) => {
          event.stopPropagation();
          copy(value);
        }}
      >
        {copied ? (
          <Icon.CopyCheck size={12} {...ICON} />
        ) : failed ? (
          <Icon.Alert size={12} {...ICON} />
        ) : (
          <Icon.Copy size={12} {...ICON} />
        )}
        {copied ? "Copied" : failed ? "Copy failed" : children}
      </Button>
    );
  }
  return (
    <IconButton
      size={size}
      label={copied ? "Copied" : failed ? "Copy failed: select it and copy by hand" : label}
      className={cx(copied && "text-good", failed && "text-bad", className)}
      onClick={(event) => {
        event.stopPropagation();
        copy(value);
      }}
    >
      {copied ? (
        <Icon.Check size={size === "sm" ? 12 : 14} {...ICON} className="text-good" />
      ) : failed ? (
        <Icon.Alert size={size === "sm" ? 12 : 14} {...ICON} />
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

/* ================================================================ choice cards */

/** A few mutually exclusive choices, each a card with a name and one line under it — the proxy
 *  vendor at setup, a mode for a run. A `radiogroup`, like `Segmented`, for when the choices
 *  deserve a line of explanation each; `Segmented` is for when a word is enough. */
export function ChoiceCards<T extends string>({
  options,
  value,
  onChange,
  ariaLabel,
  columns = 2,
}: {
  options: { value: T; label: ReactNode; hint?: ReactNode; disabled?: boolean }[];
  value: T;
  onChange: (next: T) => void;
  ariaLabel: string;
  columns?: 1 | 2 | 3;
}) {
  return (
    <div
      role="radiogroup"
      aria-label={ariaLabel}
      className={cx("grid gap-3", columns === 1 ? "grid-cols-1" : columns === 2 ? "grid-cols-2" : "grid-cols-3")}
    >
      {options.map((option) => {
        const selected = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            role="radio"
            aria-checked={selected}
            disabled={option.disabled}
            onClick={() => onChange(option.value)}
            className={cx(
              "press motion-fast flex flex-col items-start gap-1 rounded-control border px-4 py-3 text-left",
              selected ? "border-accent bg-accent-soft" : "border-line bg-surface hover:border-line-strong",
              option.disabled && "cursor-not-allowed opacity-60",
            )}
          >
            <span className="flex w-full items-center justify-between gap-2">
              <span className="text-md font-semibold text-ink">{option.label}</span>
              {selected && <Icon.Ok size={16} {...ICON} className="shrink-0 text-accent" />}
            </span>
            {option.hint && <span className="text-xs text-muted">{option.hint}</span>}
          </button>
        );
      })}
    </div>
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
 *  **The row keeps `sellable`, and the tab above it says *Active*** (2026-09-10, and that one
 *  word since 2026-12-26, at the operator's request). They are the same set said at two scales, and the two scales want two
 *  words: a tab is a heading over a list and reads as a place — *Active*, beside *Sold*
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
          "stamp inline-flex items-center gap-1.5 whitespace-nowrap text-2xs leading-none [&_svg]:size-3",
          size === "sm" ? "h-[18px] px-1.5" : "h-5 px-[7px]",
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
        "inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-control px-1.5 text-xs font-bold tabular-nums",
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

/** The copy button that waits inside a line of a table and shows under the mouse. At its usual
 *  28px it held the line that tall while nobody could see it: with one in each of the *Number*
 *  cell's two lines, a row of Inventory was 69px high (`todo.md` §53, 19). A finger still gets
 *  the whole size. */
export const COPY_IN_A_LINE =
  "opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100 pointer-coarse:opacity-100";
export const COPY_IN_A_LINE_SIZE = "h-5! w-5! pointer-coarse:h-7! pointer-coarse:w-7!";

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
        <span className={COPY_IN_A_LINE}>
          <CopyButton value={`+${phone}`} label="Copy the full number" className={COPY_IN_A_LINE_SIZE} />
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

export { dayLabel, momentLabel, pcTime, timeLabel } from "./format";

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
    <Tooltip tip={momentLabel(then)}>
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
                "relative z-10 flex h-[23px] w-[23px] shrink-0 items-center justify-center rounded-control text-xs font-bold",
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
      className={cx("h-[6px] w-full overflow-hidden rounded-control bg-sunken", className)}
      role="progressbar"
      aria-valuenow={value}
      aria-valuemax={max}
    >
      <div className={cx("h-full rounded-control transition-[width] duration-300", fill)} style={{ width: `${pct}%` }} />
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
        <span className="mb-1 flex h-10 w-10 items-center justify-center rounded-panel border border-line bg-sunken text-faint [&_svg]:size-5">
          {icon}
        </span>
      )}
      <p className="text-base font-semibold text-ink">{title}</p>
      {hint && <p className="max-w-sm text-sm text-muted">{hint}</p>}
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
    <div className="m-2 rounded-control bg-bad-soft p-3">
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
            <Button size="sm" className="mt-2" onClick={onRetry}>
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
      <MarkLoader size={14} />
      {label}
    </div>
  );
}

/* ==================================================================== controls */

/** 28 / 32 / 36 / 46. The icon beside the label is sized here, not at the call site. `xl` is the
 *  sign-in's: as tall as its 46px fields, as the website's form button is. */
const BUTTON_SIZES = {
  sm: "h-7 gap-1.5 px-2 text-sm [&>svg]:size-3.5",
  md: "h-8 gap-1.5 px-3 text-base [&>svg]:size-4",
  lg: "h-9 gap-1.5 px-4 text-base [&>svg]:size-4",
  xl: "h-[46px] gap-2 px-4 text-md [&>svg]:size-4",
} as const;

/** A button. Its `title` is shown as a `Tooltip`, not the browser's own; on a disabled button
 *  the title is the reason, and the button stays reachable by the keyboard so it can be read.
 *  `active` is the pressed state of a toggle-like button: an accent tint over the variant.
 *
 *  One that cannot be pressed — `disabled`, or `aria-disabled` where the screen still wants the
 *  click so it can say why — is drawn in neutral tokens rather than its variant dimmed
 *  (`buttonLook.ts`, the vault review's A2). */
export function Button({
  variant = "secondary",
  size = "md",
  active,
  bar = false,
  className,
  loading,
  children,
  title,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: ButtonVariant;
  size?: keyof typeof BUTTON_SIZES;
  active?: boolean;
  /** The website's full-width form button: the label at the left edge, the icon at the right. */
  bar?: boolean;
  loading?: boolean;
}) {
  // Busy is not off: `loading` keeps the look of the button that was just pressed.
  const off =
    props.disabled === true || props["aria-disabled"] === true || props["aria-disabled"] === "true";
  return (
    <Tooltip tip={title}>
      <button
        type="button"
        {...props}
        aria-pressed={active ?? props["aria-pressed"]}
        disabled={props.disabled || loading}
        className={cx(
          "press motion-fast inline-flex items-center whitespace-nowrap rounded-control font-medium",
          bar ? "w-full justify-between" : "justify-center",
          "disabled:cursor-not-allowed",
          BUTTON_SIZES[size],
          buttonLook(variant, { active, off }),
          className,
        )}
      >
        {loading && <Icon.Spinner {...ICON} className="animate-spin" />}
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
          "press motion-fast inline-flex shrink-0 items-center justify-center rounded-control",
          size === "sm" ? "h-7 w-7 [&_svg]:size-3.5" : "h-8 w-8 [&_svg]:size-4",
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
 *  `Field` sets) turns the border and the focus ring to the bad colour (§253). Red is the
 *  error's alone: a field that is only focused is ringed in `focus`, which is ink. The accent
 *  ring of D117 is a red a few degrees from the error's, and the empty email field the window
 *  opens on read as an error before anything was typed (the sign-in review's SI1, D246). */
export const inputClass =
  // A flat field on the sunken tint with a dark hairline, and a 2px ring when focused — the
  // website's field (sabamobela.com, 2026-11-13), in ink rather than its red.
  "h-[30px] w-full rounded-control border border-line-strong bg-sunken px-2.5 text-base text-ink " +
  "placeholder:text-faint outline-none transition-[border-color,box-shadow] focus:border-focus " +
  "focus:shadow-[0_0_0_1px_var(--c-focus)] disabled:cursor-not-allowed disabled:opacity-60 " +
  "aria-invalid:border-bad aria-invalid:focus:border-bad aria-invalid:focus:shadow-[0_0_0_1px_var(--c-bad)]";

export const selectClass = cx(inputClass, "cursor-pointer pr-7");

/** A toolbar select: the same box, 28 px high and as wide as its words. `selectClass` carries
 *  `w-full`, and a second width class on top of it loses to stylesheet order, not intent. */
export const selectSmClass = cx(inputClass.replace("h-[30px] w-full", "h-7 w-auto"), "cursor-pointer pr-7 text-sm");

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
  inputRef,
  ...props
}: Omit<React.InputHTMLAttributes<HTMLInputElement>, "type" | "value" | "onChange"> & {
  value: string;
  onChange: (next: string) => void;
  /** Start revealed — for a password an owner types to hand over, not one of their own. */
  defaultShown?: boolean;
  /** Say so when Caps Lock is on. For the gate, where a wrong secret costs an attempt. */
  capsHint?: boolean;
  /** The field itself, as `SearchInput` offers it: the vault step selects a wrong answer. */
  inputRef?: React.Ref<HTMLInputElement>;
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
        ref={inputRef}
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
  /** Somebody chose, and the pill has not moved for it yet. */
  const pressed = useRef(false);
  const current = options.some((option) => option.value === value) ? value : options[0]?.value;
  const onKey = (event: React.KeyboardEvent, index: number) => {
    const next = arrowTo(event.key, index, options.length, "both");
    if (next === null) return;
    event.preventDefault();
    const option = options[next];
    pressed.current = true;
    onChange(option.value);
    buttons.current.get(option.value)?.focus();
  };

  /* **Which one is open, at a glance** (2026-09-18, §269, the operator on Inventory's tabs:
     *"right now confusing which tab I am, make it more modern UI and add little animation"*).
     The open segment was `bg-surface` on `bg-sunken` — in the old dark theme two near-blacks,
     a difference the eye cannot find. It is a solid accent pill now, and one pill: it is drawn
     once, under the buttons, and **slides** to the segment chosen, so the move itself says where
     you went. Measured off the open button after every render that could move it — a count
     changing its width, the window resizing — and placed without a transition unless a person
     moved it (`segmentThumb.ts`), so a page does not open on a pill sliding in from the left
     edge, nor a dialog on one gliding after its answers. */
  const [thumb, setThumb] = useState<Thumb | null>(null);
  const placed = useRef<Thumb | null>(null);
  /* The pill marks the open segment, and only an open one. When the value is none of these — a
     filter this bar has no tab for (the Dashboard's 2FA slice, `?ready=true`, a tab whose count
     fell to 0) — nothing is drawn: measured off `current`, which falls back to the first option
     for the keyboard's sake, the pill sat on *Active* over rows that were not its (§271). */
  const chosen = options.some((option) => option.value === value) ? value : undefined;
  const open = useRef(chosen);
  open.current = chosen;
  const place = useCallback(() => {
    const button = open.current !== undefined ? buttons.current.get(open.current) : undefined;
    if (!button || !group.current) {
      placed.current = null;
      setThumb(null);
      return;
    }
    const to = { left: button.offsetLeft, width: button.offsetWidth };
    const next = nextThumb(placed.current, to, pressed.current);
    if (next === placed.current) return;
    // Used up by the move it caused, and not before: on a page that keeps its choice in the
    // address bar the move comes a render or two after the press.
    pressed.current = false;
    placed.current = next;
    setThumb(next);
  }, []);
  // After every render: the choice, or a count beside it, may have moved the open button.
  useLayoutEffect(place);
  // And when something changes size without a render here: the window, or a font arriving, which
  // widens the buttons and leaves a group already as wide as its box the size it was.
  const names = options.map((option) => option.value).join("|");
  useEffect(() => {
    if (typeof ResizeObserver === "undefined" || !group.current) return;
    const observer = new ResizeObserver(place);
    observer.observe(group.current);
    for (const button of buttons.current.values()) observer.observe(button);
    return () => observer.disconnect();
  }, [place, names]);

  return (
    <div
      ref={group}
      role="radiogroup"
      aria-label={ariaLabel}
      // Never wraps: below its own width the bar scrolls sideways, and the pill scrolls with it.
      className="scroll-x relative inline-flex max-w-full shrink-0 gap-0.5 overflow-x-auto rounded-panel border border-line-strong bg-sunken p-0.5"
    >
      {thumb && (
        <span
          aria-hidden
          className={cx(
            "absolute top-0.5 bottom-0.5 rounded-control bg-accent",
            thumb.slides && "transition-[transform,width] duration-[220ms] ease-[cubic-bezier(0.2,0,0,1)]",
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
              onClick={() => {
                pressed.current = option.value !== value;
                onChange(option.value);
              }}
              onKeyDown={(event) => onKey(event, index)}
              className={cx(
                "press motion-fast relative z-[1] inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-control text-sm font-medium",
                size === "sm" ? "h-6 px-2.5" : "h-7 px-3",
                active
                  ? cx("text-accent-ink", !thumb && "bg-accent")
                  : "text-muted hover:bg-surface hover:text-ink",
              )}
            >
              {option.label}
              {option.count !== undefined && (
                <span
                  className={cx(
                    "motion-fast rounded-control px-1.5 text-2xs font-semibold tabular-nums",
                    active ? "bg-accent-ink text-accent" : toneClass(option.tone ?? "neutral"),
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
  disabled = false,
  inputRef,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label?: ReactNode;
  indeterminate?: boolean;
  description?: ReactNode;
  /** Shown, not changeable — a state this screen reports but cannot undo. */
  disabled?: boolean;
  /** The box's name when it has no `label` beside it — a table's row boxes. Without one it was
   *  read as "checkbox, not checked" twenty-eight times down Inventory (§253). */
  ariaLabel?: string;
  /** The box itself, for a screen that hands it the keyboard: a *Continue* pressed before the
   *  box was ticked says so and moves the focus here (the vault review's A2). */
  inputRef?: React.RefObject<HTMLInputElement | null>;
}) {
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (ref.current) ref.current.indeterminate = !!indeterminate && !checked;
  }, [indeterminate, checked]);

  const input = (
    <input
      ref={(element) => {
        ref.current = element;
        if (inputRef) inputRef.current = element;
      }}
      type="checkbox"
      aria-label={label ? undefined : ariaLabel}
      checked={checked}
      disabled={disabled}
      onChange={(event) => onChange(event.target.checked)}
      onClick={(event) => event.stopPropagation()}
      className="h-[14px] w-[14px] shrink-0 cursor-pointer rounded accent-[var(--c-accent)] disabled:cursor-not-allowed"
    />
  );

  if (!label) return input;
  if (description) {
    return (
      <label
        className={cx(
          "flex select-none items-start gap-2.5",
          disabled ? "cursor-not-allowed opacity-70" : "cursor-pointer",
        )}
      >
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
        "press inline-flex h-[28px] cursor-pointer select-none items-center gap-1.5 rounded-control border px-2 text-sm",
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
          "pointer-events-none relative ml-[2px] rounded-full bg-raised",
          "transition-transform duration-[160ms] ease-[cubic-bezier(0.2,0,0,1)]",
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
const overlays = new OverlayStack();

/* One Escape listener for every overlay, installed when this module loads — before any page's
   own window listener — so the key closes the top layer and goes no further. A key that did not
   close anything (nothing open) passes through untouched. */
if (typeof window !== "undefined") {
  window.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.defaultPrevented) return;
    if (overlays.closeTop()) event.stopImmediatePropagation();
  });
}

/** Puts an overlay that draws itself (the command palette, the tour) on the stack while it is
 *  open, so the one Escape closes it when it is on top and nothing under it. */
export function useOverlayLayer(open: boolean, close: () => void) {
  const latest = useRef(close);
  latest.current = close;
  useEffect(() => {
    if (!open) return;
    return overlays.push(() => latest.current());
  }, [open]);
}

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
    const release = overlays.push(() => close());
    document.addEventListener("mousedown", onDown);
    return () => {
      document.removeEventListener("mousedown", onDown);
      release();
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

/** A controlled popover: the caller owns `open`. Portalled to `<body>` with viewport clamping so
 *  filter panels and column header menus are never clipped by `.table-scroll` or `overflow-hidden`. */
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
  const panel = useRef<HTMLDivElement>(null);
  useDismissable(open, onClose, box, panel);

  const [at, setAt] = useState<{ top: number; left: number } | null>(null);

  useLayoutEffect(() => {
    if (!open) {
      setAt(null);
      return;
    }
    const place = () => {
      const rect = box.current?.getBoundingClientRect();
      if (!rect) return;
      const panelWidth =
        panel.current?.offsetWidth || (typeof width === "number" ? width : 300);
      const panelHeight = panel.current?.offsetHeight ?? 0;
      const GAP = 6;
      const EDGE = 8;
      const below = window.innerHeight - rect.bottom;
      const above = rect.top;

      let placement = side;
      if (side === "bottom" && panelHeight && below < panelHeight + GAP + EDGE && above > below) {
        placement = "top";
      } else if (side === "top" && panelHeight && above < panelHeight + GAP + EDGE && below > above) {
        placement = "bottom";
      }

      const top =
        placement === "top"
          ? Math.max(EDGE, rect.top - panelHeight - GAP)
          : Math.min(rect.bottom + GAP, Math.max(EDGE, window.innerHeight - panelHeight - EDGE));
      const wanted = align === "right" ? rect.right - panelWidth : rect.left;
      const left = Math.min(
        Math.max(EDGE, wanted),
        Math.max(EDGE, window.innerWidth - panelWidth - EDGE),
      );
      setAt({ top, left });
    };

    place();
    const raf = window.requestAnimationFrame(place);
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => {
      window.cancelAnimationFrame(raf);
      window.removeEventListener("scroll", place, true);
      window.removeEventListener("resize", place);
    };
  }, [open, align, side, width]);

  return (
    <div ref={box} className={cx("relative", className)}>
      {anchor}
      {open &&
        createPortal(
          <div
            ref={panel}
            className="pop pop-in fixed z-[100]"
            style={{
              width,
              top: at?.top ?? 0,
              left: at?.left ?? 0,
              visibility: at ? "visible" : "hidden",
            }}
          >
            {children}
          </div>,
          document.body,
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
        {icon && (
          <span className={cx("shrink-0 [&_svg]:size-3.5", active ? "text-accent" : "text-faint")}>{icon}</span>
        )}
        <span className="min-w-0 flex-1 truncate">{children}</span>
        {right && <span className="shrink-0 text-faint">{right}</span>}
      </button>
    </Tooltip>
  );
}

/** A heading over some items. Seen, not read: a menu holds items, and each item names itself. */
export function MenuLabel({ children }: { children: ReactNode }) {
  return (
    <p aria-hidden="true" className="px-2.5 pb-1 pt-2 text-xs font-medium text-faint">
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
  return overlays.size > 0;
}

//: Everything a person can reach with Tab. Used to keep focus inside an open overlay.
const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), ' +
  'textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** For the backdrop of a panel or a dialog: what closes it on a click outside (`outsidePress`). */
export function useOutsidePress(close: () => void) {
  const began = useRef(false);
  return outsidePress(began, close);
}

function useDismiss(onClose: () => void, dismissible = true) {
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
  const dismissibleRef = useRef(dismissible);
  useLayoutEffect(() => {
    closeRef.current = onClose;
    dismissibleRef.current = dismissible;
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
    const layer = layerFor(() => dismissibleRef.current, () => closeRef.current());
    const release = overlays.push(layer);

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
      // Escape is the shared listener's; this one keeps Tab inside the top layer only.
      if (event.key !== "Tab" || !overlays.isTop(layer)) return;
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
      release();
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
  dismissible = true,
}: {
  title: string;
  subtitle?: ReactNode;
  onClose: () => void;
  /** `false` while a close by accident would lose something: a sign-in waiting for its code, a
   *  sync being watched. A click on the dimmed page and Escape then do nothing; the ✕ and the
   *  dialog's own buttons still close it (the setup review's S4). */
  dismissible?: boolean;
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
  width?: "sm" | "md" | "lg" | "xl" | "full";
  icon?: ReactNode;
  bodyClassName?: string;
  tone?: "danger";
}) {
  const box = useDismiss(onClose, dismissible);
  const outside = useOutsidePress(onClose);
  // 480 / 640 / 800 / 960 / 96 vw. Below that width a dialog is simply the window's width.
  const max = {
    sm: "max-w-[480px]",
    md: "max-w-[640px]",
    lg: "max-w-[800px]",
    xl: "max-w-[960px]",
    full: "max-w-[96vw]",
  }[width];

  return createPortal(
    <div
      className="scrim-in fixed inset-0 z-50 flex items-center justify-center bg-scrim p-2 sm:p-4"
      {...(dismissible ? outside : {})}
    >
      <div
        ref={box}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabIndex={-1}
        onClick={(event) => event.stopPropagation()}
        className={cx(
          "float dialog-in mx-auto flex w-full flex-col overflow-hidden",
          isFullscreen ? "fixed inset-4 z-50 max-h-none max-w-none" : cx("max-h-[90vh]", max),
        )}
      >
        <div className="flex min-h-12 shrink-0 items-center justify-between gap-3 border-b border-line px-4 py-2">
          <div className="flex min-w-0 items-center gap-3">
            {icon && (
              <span
                className={cx(
                  "flex h-8 w-8 shrink-0 items-center justify-center rounded-control [&_svg]:size-4",
                  tone === "danger" ? "bg-bad-soft text-bad" : "bg-accent-soft text-accent",
                )}
              >
                {icon}
              </span>
            )}
            <div className="min-w-0 flex-1">
              <h2 className="truncate font-display text-lg font-extrabold tracking-tight text-ink">{title}</h2>
              {subtitle && <p className="truncate text-sm text-muted">{subtitle}</p>}
            </div>
          </div>
          <span className="-mr-1 flex shrink-0 items-center gap-0.5">
            {onMinimize && (
              <IconButton label="Minimize" onClick={onMinimize}>
                <Icon.Minus {...ICON} />
              </IconButton>
            )}
            {onFullscreen && (
              <IconButton label={isFullscreen ? "Exit full screen" : "Full screen"} onClick={onFullscreen}>
                {isFullscreen ? <Icon.ExitFullscreen {...ICON} /> : <Icon.Fullscreen {...ICON} />}
              </IconButton>
            )}
            <IconButton label="Close" onClick={onClose}>
              <Icon.X {...ICON} />
            </IconButton>
          </span>
        </div>

        {head && <div className="shrink-0 border-b border-line px-4 py-2">{head}</div>}

        <div className={cx("scroll-area min-h-0 flex-1", bodyClassName ?? "p-4")}>
          {children}
        </div>

        {footer && (
          <div className="flex shrink-0 flex-wrap items-center justify-end gap-2 border-t border-line bg-sunken px-4 py-2.5">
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
  width = "md",
  icon,
  header,
  bodyRef,
  bodyClassName,
  tabs,
  tab,
  onTab,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  /** 480 / 640 / 800. Below that width a drawer is the window's width. */
  width?: "sm" | "md" | "lg";
  icon?: ReactNode;
  /** Controls drawn beside the close button. */
  header?: ReactNode;
  /** The scrolling body, for a caller that needs to drive it — a chat that opens at the
   *  bottom and keeps its place while older messages load in above. */
  bodyRef?: React.Ref<HTMLDivElement>;
  bodyClassName?: string;
  /** A sticky tab strip under the header. The caller owns which tab is open. */
  tabs?: { value: string; label: string; count?: number }[];
  tab?: string;
  onTab?: (next: string) => void;
}) {
  const box = useDismiss(onClose);
  const outside = useOutsidePress(onClose);
  const max = { sm: "max-w-[480px]", md: "max-w-[640px]", lg: "max-w-[800px]" }[width];
  return createPortal(
    <div className="scrim-in fixed inset-0 z-40 flex justify-end bg-scrim" {...outside}>
      <aside
        ref={box}
        role="dialog"
        aria-modal="true"
        aria-label={typeof title === "string" ? title : undefined}
        tabIndex={-1}
        onClick={(event) => event.stopPropagation()}
        className={cx("drawer-in flex h-full w-full flex-col border-l border-line bg-surface shadow-float", max)}
      >
        <div className="flex min-h-12 shrink-0 items-center justify-between gap-3 border-b border-line px-4 py-2">
          <div className="flex min-w-0 items-center gap-3">
            {icon && (
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-control bg-accent-soft text-accent [&_svg]:size-4">
                {icon}
              </span>
            )}
            <div className="min-w-0">
              <h2 className="truncate font-display text-lg font-extrabold tracking-tight text-ink">{title}</h2>
              {subtitle && <div className="text-sm text-muted">{subtitle}</div>}
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-1">
            {header}
            <IconButton label="Close" onClick={onClose} className="-mr-1">
              <Icon.X {...ICON} />
            </IconButton>
          </div>
        </div>
        {tabs && tab !== undefined && onTab && (
          <div className="sticky top-0 z-[1] shrink-0 bg-surface px-2">
            <Tabs tabs={tabs} value={tab} onChange={onTab} />
          </div>
        )}
        <div ref={bodyRef} className={cx("scroll-area min-h-0 flex-1", bodyClassName ?? "p-4")}>
          {children}
        </div>
        {footer && (
          <div className="flex shrink-0 flex-wrap items-center justify-end gap-2 border-t border-line bg-sunken px-4 py-2.5">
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
export { duration as humanWindow } from "./format";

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
