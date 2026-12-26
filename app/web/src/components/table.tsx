/**
 * One table, used by every screen.
 *
 * The second version. The first put a filter box under every column heading and a
 * toolbar of tiny icons above the table; it worked, and it looked like a spreadsheet
 * someone was still setting up. This one is organised the way people actually use a
 * table:
 *
 * * **One toolbar.** Search on the left, then quick tabs for the one dimension everyone
 *   filters by (state), then a **Filters** panel for everything else, then the chips for
 *   what is currently applied. On the right: the count, the column chooser, density.
 * * **Headers are menus.** Click a heading for sort, a filter on that column, pin, hide —
 *   the controls live where the column is, without taking a row of the screen.
 * * **A pinned identity column on the left and a pinned actions column on the right**, so
 *   the row stays recognisable and actionable while the middle scrolls.
 * * **A selection bar that floats** over the bottom of the table while rows are ticked,
 *   naming the count and offering the bulk actions. The toolbar does not jump.
 * * **Keyboard**: `j`/`k` move, `Enter` opens, `Esc` clears.
 * * **A totals row**, striping, density and column visibility, remembered per table.
 *
 * Sorting, filtering and search are client-side by default. Pass the controlled props to
 * drive them from the server — which a server-paged screen must do, because filtering one
 * page of fifty is not filtering.
 */

import type { ReactNode } from "react";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { cx } from "./cx";
import * as Icon from "./icons";
import { ICON } from "./icons";
import {
  Button,
  Checkbox,
  Dropdown,
  EmptyState,
  ErrorState,
  FilterChips,
  IconButton,
  Kbd,
  MenuDivider,
  MenuItem,
  MenuLabel,
  Popover,
  SearchInput,
  Segmented,
  anOverlayIsOpen,
  inputClass,
  isTypingTarget,
  selectClass,
  type FilterChip,
  type SegmentTone,
} from "./ui";
import { pressesItself, rowKey } from "./rowKeys";
import { Tooltip } from "./tooltip";

export type Align = "left" | "right" | "center";

export type Option =
  | string
  | {
    value: string;
    label: string;
    /** True count for this option (drawn right-aligned in mono; omitted from chip text). */
    count?: number;
    /** Optional section heading inside a multi-select list. */
    group?: string;
    /** Optional leading visual (flag, tone dot, icon). */
    icon?: ReactNode;
  };

export type Column<T> = {
  key: string;
  header: ReactNode;
  /** Longer description, shown as a tooltip and in the column chooser. */
  title?: string;
  /** Fixed width. Give one to every column holding a number, a pill or a date. */
  width?: string;
  /** Let this column take the table's slack instead of the spacer.
   *
   *  Default is off, because the spacer exists to stop a matrix's label column drifting
   *  away from its numbers. But a column holding free text — a path, a note, a reason —
   *  wants the opposite: the activity log truncated `33 accounts from the...` at 200px
   *  with 693px of spacer sitting empty beside it. `width` still applies as the minimum. */
  grow?: boolean;
  align?: Align;
  /** The comparable, filterable, searchable value. Without it a column cannot sort or filter. */
  value?: (row: T) => string | number | null | undefined;
  /** Sort on something other than `value`, when the useful filter and the useful order are
   *  different questions.
   *
   *  Inventory's *Worth* is the case: the filter worth having is *which buyer would pay*
   *  (a name, a handful of choices), and the order worth having is *how much* (a number).
   *  One accessor cannot be both without making one of them wrong. */
  sortValue?: (row: T) => string | number | null | undefined;
  /** The values this row should match on, when a row legitimately has more than one.
   *
   *  `value` is one string, which is right for one country or one status. Inventory's *Worth*
   *  is not: when three buyers pay the same for Germany, all three are the best buyer, and a
   *  filter built on the winner alone hides a row from two buyers who would take it. Returning
   *  every one of them makes "show me what TG GET would take" answer truthfully. Falls back to
   *  `value` when absent. */
  filterValue?: (row: T) => string[];
  /** What is drawn. Defaults to `value`. */
  render?: (row: T, index: number) => ReactNode;
  sortable?: boolean;
  /** `text` — a box · `select` — one of · `multi` — any of (comma-joined in the filter map). */
  filter?: "text" | "select" | "multi";
  /** The key this column's filter is stored under, when it is not the column's own.
   *
   *  A column can carry a filter about something other than the value it prints: Inventory's
   *  **Number** cell holds the number *and* its country, and the country is what the server
   *  narrows on (`?country=`). Without this the filter would be written under `phone` while
   *  the page reads it back under `country`, so choosing a country would do nothing at all. */
  filterKey?: string;
  /** This column's filter is turned into a **request** by the parent; do not also apply it here.
   *
   *  Without it, `onFiltersChange` was all-or-nothing: providing the callback told the table
   *  the *server* filtered, so it applied none of them itself. On Inventory that silently threw
   *  away every filter the server does not know about — *Worth* is derived in the browser from
   *  the live price list, so picking a best buyer set a chip, changed nothing, and looked
   *  broken. Mark the columns the parent really does send (country, health); everything else
   *  filters here, where its value actually lives. */
  serverFilter?: boolean;
  /** This column's **sort** is turned into a request by the parent; do not also sort here.
   *
   *  The same shape as `serverFilter`, and it was the same bug in the other half: providing
   *  `onSortChange` told the table the server sorted, so it sorted nothing itself — and
   *  Inventory's handler discarded any key it had no server column for. *Worth* is the case
   *  again: it carried a `sortValue` that this file's own comment holds up as the reason
   *  `sortValue` exists, and nothing could ever call it, because the price is derived in the
   *  browser and `?sort=worth` means nothing to the API. */
  serverSort?: boolean;
  /** Fixed choices for a select filter; otherwise built from the rows present. */
  options?: Option[];
  /** Custom popover width (px) when opening this column's header menu. */
  filterWidth?: number;
  /** Override the active-filter badge count shown on the column header (e.g. when a header embeds both date range and options). */
  filterCount?: number;
  /** Optional header section rendered above the built-in filter options inside the column popover. */
  filterTop?: (ctx: { close: () => void }) => ReactNode;
  /** Custom filter UI replacing the built-in option list inside the column popover. */
  filterCustom?: (ctx: { close: () => void }) => ReactNode;
  /** Custom clear handler when clicking Clear inside the column header popover. */
  onClearFilter?: () => void;
  /** Skip auto-generating a `col:<key>` chip when `extraChips` already renders the canonical server chip(s). */
  omitAutoChip?: boolean;
  /** Label in the Filters panel and on chips, when the header is too terse. */
  filterLabel?: string;
  /** Keep visible while the table scrolls sideways. Left only — for a right-hand column
   *  use the table's `actions` prop, which pins and gives it a heading.
   *
   *  `"right"` used to be accepted here and silently did nothing: only left offsets are
   *  computed, so the column stayed wherever it sat in the array, with whatever header it
   *  declared. Removed rather than implemented, because the `actions` prop already is the
   *  right-hand column. */
  pin?: boolean | "left";
  /** A footer cell — usually a sum. Given every row currently displayed. */
  total?: (rows: T[]) => ReactNode;
  /** A heading spanning this and its neighbours, drawn above the header row. */
  group?: string;
  /** Never offer to hide this one. */
  required?: boolean;
  /** Off until someone turns it on in the column chooser. */
  defaultHidden?: boolean;
  /** Clip long text with an ellipsis rather than wrapping. */
  ellipsis?: boolean;
};

export type SortState = { key: string; dir: "asc" | "desc" } | null;

export type QuickFilter = {
  value: string;
  onChange: (next: string) => void;
  /** `tone` colours a tab's count by what it counts — stock, a fate, a wait (§269). A `null`
   *  count is one still being counted (see `Segmented`). */
  options: { value: string; label: ReactNode; count?: number | null; title?: string; tone?: SegmentTone }[];
};

const ALIGN: Record<Align, string> = {
  left: "text-left",
  right: "text-right",
  center: "text-center",
};

const CHECK_W = 38;
const NUMBER_W = 46;

/** How many placeholder rows a loading table draws, and the bar lengths they cycle through. */
const SKELETON_ROWS = 12;
const SKELETON_WIDTHS = ["w-24", "w-14", "w-20", "w-16", "w-28", "w-12", "w-20"];

/** How long the box waits, once typing stops, before a **server** search is actually asked.
 *
 *  Long enough that a number typed at speed is one request rather than twelve; short enough
 *  that a pause reads as an answer arriving rather than as a lag. Only tables whose parent
 *  handles the search (`onSearchChange`) wait at all — one the browser answers is free, and
 *  delaying a free answer is the only way to make it feel slow. */
const SEARCH_DEBOUNCE_MS = 220;

/** Per-table preferences, remembered. */
type Prefs = { dense: boolean; striped: boolean; numbers: boolean; hidden: string[]; shown: string[] };

function loadPrefs(id: string | undefined, fallback: Prefs): Prefs {
  if (!id) return fallback;
  try {
    const raw = localStorage.getItem(`tgsell.table.${id}`);
    return raw ? { ...fallback, ...(JSON.parse(raw) as Partial<Prefs>) } : fallback;
  } catch {
    return fallback;
  }
}

function px(width: string | undefined, fallback: number): number {
  if (!width) return fallback;
  const parsed = parseInt(width, 10);
  return Number.isFinite(parsed) ? parsed : fallback;
}

function optionValue(option: Option): string {
  return typeof option === "string" ? option : option.value;
}

function optionLabel(option: Option): string {
  return typeof option === "string" ? option.replace(/_/g, " ") : option.label;
}

export function DataTable<T>({
  id,
  rows,
  columns,
  getKey,
  rowLabel,
  loading,
  replacing = false,
  error,
  onRetry,
  empty,
  sl = false,
  slStart = 0,
  onRowClick,
  rowTone,
  activeKey,
  selected,
  onSelectedChange,
  selectionActions,
  selectionNote,
  selectionBar = true,
  sort: controlledSort,
  onSortChange,
  filters: controlledFilters,
  onFiltersChange,
  search: controlledSearch,
  onSearchChange,
  searchPlaceholder = "Search",
  searchable = true,
  quick,
  extraChips,
  onClearAll,
  actions,
  actionsWidth = "112px",
  filterPanel = false,
  toolbar,
  toolbarLeft,
  dense: denseDefault = false,
  striped: stripedDefault = false,
  controls = true,
  controlsPortal,
  totals,
  pageSize,
  onPageSize,
  title,
  footer,
  keyboard = false,
  tourId,
  minWidth,
}: {
  /** Stable id, so density, striping and hidden columns are remembered for this table. */
  id?: string;
  rows: T[];
  columns: Column<T>[];
  getKey: (row: T) => string | number;
  /** How a row is named to a screen reader — its row box reads "Select" and this. Without it,
   *  "row 12". A masked number, never the full one: the name is read aloud (§253). */
  rowLabel?: (row: T) => string;
  loading?: boolean;
  /** The rows on screen are the previous view's, kept while this one loads (a query's
   *  placeholder data). Drawn faded and not clickable, in place — so a change of tab or page
   *  shows at once, and nothing is ticked or opened from a view that is on its way out. */
  replacing?: boolean;
  error?: unknown;
  onRetry?: () => void;
  empty?: ReactNode;
  /** Row numbers on by default. The view menu can toggle them either way. */
  sl?: boolean;
  /** Offset for server paging, so page 2 starts at 51 rather than 1. */
  slStart?: number;
  onRowClick?: (row: T) => void;
  rowTone?: (row: T) => "bad" | "warn" | undefined;
  /** The row currently open somewhere else (a drawer), drawn highlighted. */
  activeKey?: string | number | null;
  selected?: Set<string>;
  onSelectedChange?: (next: Set<string>) => void;
  /** Buttons for the bar that floats over the table while rows are selected. */
  selectionActions?: (selected: Set<string>) => ReactNode;
  /** Off where the page around the table has the actions and the count already, as a dialog's
   *  footer does: the bar would say them twice, over a row. */
  selectionBar?: boolean;
  /** One short phrase about *this* selection, drawn beside the count in the same bar.
   *  For the case where the page did the ticking rather than the operator: the bar says how
   *  many are selected, and this says what they have in common. */
  selectionNote?: (selected: Set<string>) => ReactNode;
  sort?: SortState;
  onSortChange?: (next: SortState) => void;
  filters?: Record<string, string>;
  onFiltersChange?: (next: Record<string, string>) => void;
  /** The toolbar search. Client-side across every column's value unless controlled. */
  search?: string;
  onSearchChange?: (next: string) => void;
  searchPlaceholder?: string;
  /** Draw the search box. Off for small embedded lists. */
  searchable?: boolean;
  /** Quick tabs for the one dimension everyone filters by. */
  quick?: QuickFilter;
  /** Chips for filters that live outside the table (a URL flag, a date range). */
  extraChips?: FilterChip[];
  /** Clears everything — column filters, search and the extra chips. */
  onClearAll?: () => void;
  /** The pinned actions column. Return the buttons for one row. */
  actions?: (row: T) => ReactNode;
  actionsWidth?: string;
  /** Draw the toolbar's **Filters** button. Columns keep their own header filters either way. */
  filterPanel?: boolean;
  /** Extra controls at the right-hand end of the toolbar. */
  toolbar?: ReactNode;
  /** Extra controls after the search box. */
  toolbarLeft?: ReactNode;
  dense?: boolean;
  striped?: boolean;
  /** The view menu (columns, density, stripes, numbers). */
  controls?: boolean;
  /** Where to draw the view menu, when it belongs somewhere other than this table's own
   *  toolbar — a tab bar the table shares with its siblings, say. Given a node, the menu is
   *  portalled into it and the toolbar stops reserving a row for a single button. */
  controlsPortal?: Element | null;
  /** Draw the totals row. Only columns with a `total` contribute. */
  totals?: boolean;
  /** How big a page is, and how to change it. Drawn in the **View** menu beside the other
   *  row settings (§218) — the table itself does no paging. */
  pageSize?: number;
  onPageSize?: (next: number) => void;
  title?: ReactNode;
  footer?: ReactNode | ((context: { visible: T[]; selected: Set<string> }) => ReactNode);
  /** j / k / Enter navigation. */
  keyboard?: boolean;
  tourId?: string;
  /** Force a horizontal scroll rather than squeezing columns below this width. */
  minWidth?: string;
}) {
  const [prefs, setPrefs] = useState<Prefs>(() =>
    loadPrefs(id, {
      dense: denseDefault,
      striped: stripedDefault,
      numbers: sl,
      hidden: [],
      shown: [],
    }),
  );

  useEffect(() => {
    if (!id) return;
    try {
      localStorage.setItem(`tgsell.table.${id}`, JSON.stringify(prefs));
    } catch {
      // A forgotten preference is a small loss; refusing to render is a bigger one.
    }
  }, [id, prefs]);

  const [ownSort, setOwnSort] = useState<SortState>(null);
  const [ownFilters, setOwnFilters] = useState<Record<string, string>>({});
  const [ownSearch, setOwnSearch] = useState("");
  const [menuKey, setMenuKey] = useState<string | null>(null);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [cursor, setCursor] = useState<number | null>(null);
  const [scrollEdges, setScrollEdges] = useState({ left: false, right: false });

  const serverSorted = onSortChange !== undefined;
  const serverFiltered = onFiltersChange !== undefined;
  const serverSearched = onSearchChange !== undefined;

  const sort = controlledSort !== undefined ? controlledSort : ownSort;
  const filters = controlledFilters ?? ownFilters;
  const search = controlledSearch ?? ownSearch;

  const setSort = (next: SortState) => (onSortChange ? onSortChange(next) : setOwnSort(next));
  const setFilters = (next: Record<string, string>) =>
    onFiltersChange ? onFiltersChange(next) : setOwnFilters(next);
  const setSearch = (next: string) => (onSearchChange ? onSearchChange(next) : setOwnSearch(next));

  /* What is in the box, which is not always what has been asked for.
   *
   * A search the **browser** answers is instant and free, so the box and the filter are one
   * value. A search that reaches the **server** is neither, and this was wired straight
   * through to it: on Inventory every keystroke rewrote the URL, which re-ran the query —
   * so typing a twelve-digit number fired twelve full requests, each one a `LIKE '%…%'` over
   * every account in the database (a leading wildcard, so no index can help), a `COUNT` of
   * the same, a readiness pass over the page it returned and a sales join on top. Eleven of
   * the twelve were thrown away before they landed. Each also cleared the row selection,
   * because Inventory drops it whenever the URL changes.
   *
   * The box keeps up with the typing; the request waits for a pause. **Clearing does not
   * wait** — the ✕ and *Clear all* are deliberate acts with one obvious result, and a fifth
   * of a second before the whole list comes back is the one case where the delay would be
   * felt rather than hidden. */
  const [typed, setTyped] = useState(search);
  const searchTimer = useRef<number | undefined>(undefined);
  useEffect(() => {
    // The committed value changed — by the timer below, or by something else entirely (the
    // empty state's *Clear filters*, a chip, a link pasted in). Either way the box shows it
    // and anything still pending is stale.
    window.clearTimeout(searchTimer.current);
    setTyped(search);
  }, [search]);
  useEffect(() => () => window.clearTimeout(searchTimer.current), []);
  const onTypeSearch = (next: string) => {
    if (!serverSearched) return setSearch(next);
    setTyped(next);
    window.clearTimeout(searchTimer.current);
    if (!next) return setSearch("");
    searchTimer.current = window.setTimeout(() => setSearch(next), SEARCH_DEBOUNCE_MS);
  };

  /**
   * Is this column off the screen? Only because someone put it away, or because it starts off
   * (`defaultHidden`). A narrow window never drops a column: the table scrolls sideways, with
   * the pinned first and last columns holding still (2026-11-04 redesign).
   */
  const isHidden = useCallback(
    (column: Column<T>) => {
      if (column.required) return false;
      if (prefs.hidden.includes(column.key)) return true;
      if (prefs.shown.includes(column.key)) return false;
      return !!column.defaultHidden;
    },
    [prefs.hidden, prefs.shown],
  );

  const visibleColumns = useMemo(() => columns.filter((column) => !isHidden(column)), [columns, isHidden]);

  const filterable = columns.filter((column) => column.filter && (column.value || column.filterValue));
  const activeFilterKeys = Object.keys(filters).filter((key) => filters[key]);
  const hasGroups = visibleColumns.some((column) => column.group);

  /** Options for a select filter, from the values actually present. Keyed by `filterKeyOf` so
   *  columns carrying a `filterKey` (such as Number → `country`) resolve cleanly in chips too. */
  const optionsFor = useMemo(() => {
    const map = new Map<string, Option[]>();
    for (const column of filterable) {
      if (column.filter === "text") continue;
      const fk = filterKeyOf(column);
      if (column.options) {
        map.set(fk, column.options);
        continue;
      }
      const seen = new Set<string>();
      for (const row of rows) {
        const values = column.filterValue
          ? column.filterValue(row)
          : [column.value!(row)];
        for (const value of values) {
          if (value !== null && value !== undefined && value !== "") seen.add(String(value));
        }
      }
      map.set(fk, [...seen].sort());
    }
    return map;
  }, [rows, filterable]);

  const visible = useMemo(() => {
    let out = rows;

    if (!serverSearched && search.trim()) {
      const needle = search.trim().toLowerCase();
      out = out.filter((row) =>
        columns.some((column) => {
          if (!column.value) return false;
          const value = column.value(row);
          return value !== null && value !== undefined && String(value).toLowerCase().includes(needle);
        }),
      );
    }

    /* Per column, not per table. A column the parent turns into a request is already applied
       by the time these rows arrive; every other one is applied right here. */
    if (activeFilterKeys.length) {
      out = out.filter((row) =>
        columns.every((column) => {
          if (serverFiltered && column.serverFilter) return true;
          const term = filters[filterKeyOf(column)];
          if (!term || (!column.value && !column.filterValue)) return true;
          if (column.filterValue) {
            const values = column.filterValue(row);
            if (column.filter === "multi") {
              const wanted = new Set(term.split(","));
              return values.some((entry) => wanted.has(entry));
            }
            return values.includes(term);
          }
          const value = column.value!(row);
          const text = value === null || value === undefined ? "" : String(value);
          if (column.filter === "select") return text === term;
          if (column.filter === "multi") return term.split(",").includes(text);
          return text.toLowerCase().includes(term.toLowerCase());
        }),
      );
    }

    /* Per column, like the filters above: a column the parent orders server-side arrives
       already ordered; every other one is ordered here, where its value lives. */
    const sortColumn = sort ? columns.find((entry) => entry.key === sort.key) : undefined;
    if (sort && !(serverSorted && sortColumn?.serverSort)) {
      const column = sortColumn;
      const order = column?.sortValue ?? column?.value;
      if (order) {
        const direction = sort.dir === "asc" ? 1 : -1;
        out = [...out].sort((a, b) => {
          const left = order(a);
          const right = order(b);
          // Missing values sort last in both directions — an empty cell is not "smallest".
          if (left === null || left === undefined || left === "") return 1;
          if (right === null || right === undefined || right === "") return -1;
          if (typeof left === "number" && typeof right === "number") {
            return (left - right) * direction;
          }
          return String(left).localeCompare(String(right)) * direction;
        });
      }
    }

    return out;
  }, [rows, columns, filters, sort, search, activeFilterKeys.length, serverFiltered, serverSorted, serverSearched]);

  const toggleSort = (column: Column<T>, dir?: "asc" | "desc") => {
    if (!column.sortable || (!column.value && !column.sortValue)) return;
    if (dir) {
      setSort(sort?.key === column.key && sort.dir === dir ? null : { key: column.key, dir });
      return;
    }
    if (sort?.key !== column.key) setSort({ key: column.key, dir: "asc" });
    else if (sort.dir === "asc") setSort({ key: column.key, dir: "desc" });
    else setSort(null);
  };

  const selectable = !!selected && !!onSelectedChange;
  const keys = visible.map((row) => String(getKey(row)));
  const allSelected = selectable && keys.length > 0 && keys.every((key) => selected!.has(key));
  const someSelected = selectable && keys.some((key) => selected!.has(key));

  const rowHeight = prefs.dense ? "h-8" : "h-9";
  const pad = prefs.dense ? "px-3 py-[3px]" : "px-3 py-[6px]";
  const numbers = prefs.numbers;

  /* ---- pinned offsets ------------------------------------------------- */
  const leftPinned = visibleColumns.filter((column) => column.pin === true || column.pin === "left");
  const leftOffsets = new Map<string, number>();
  const hasActions = !!actions;
  let offset = (selectable ? CHECK_W : 0) + (numbers ? NUMBER_W : 0);
  for (const column of leftPinned) {
    leftOffsets.set(column.key, offset);
    offset += px(column.width, 140);
  }
  const lastLeftPinned = leftPinned[leftPinned.length - 1]?.key;
  const hasRight = hasActions;
  /** When a column takes the slack, the spacer must give it up rather than compete. */
  const hasGrow = visibleColumns.some((column) => column.grow);
  const spacer = hasGrow ? "w-0" : "w-full";

  /* ---- the width below which the table scrolls instead of squeezing ------
     `minWidth` was a documented prop with no users and no default, so every table crushed
     its columns instead: inventory's ten columns compressed into 570px of a 640px window
     before a horizontal scrollbar ever appeared, which turns a readable row into a column
     of hyphenated stubs. Summing what the columns asked for makes the scrollbar arrive at
     the moment they stop fitting, on every table, without each page having to remember.
     An explicit `minWidth` still wins. */
  const columnsNeed =
    (selectable ? CHECK_W : 0) +
    (numbers ? NUMBER_W : 0) +
    (hasActions ? px(actionsWidth, 112) : 0) +
    // No second filter: `visibleColumns` already drops what the window is too narrow for.
    visibleColumns.reduce((total, column) => total + px(column.width, 140), 0);
  const tableMinWidth = minWidth ?? `${columnsNeed}px`;

  const pinClass = (column: Column<T>, isHeader: boolean, background: string) => {
    const left = leftOffsets.get(column.key);
    if (left === undefined) return "";
    return cx(
      "sticky z-[5]",
      isHeader ? "" : background,
      column.key === lastLeftPinned && scrollEdges.left && "pin-left-shadow",
    );
  };

  /* ---- scroll edges ----------------------------------------------------- */
  const scroller = useRef<HTMLDivElement>(null);
  const onScroll = useCallback(() => {
    const element = scroller.current;
    if (!element) return;
    const left = element.scrollLeft > 0;
    const right = element.scrollLeft + element.clientWidth < element.scrollWidth - 1;
    setScrollEdges((current) =>
      current.left === left && current.right === right ? current : { left, right },
    );
  }, []);
  useEffect(() => {
    onScroll();
  }, [onScroll, visible.length, visibleColumns.length]);

  /* ---- keyboard --------------------------------------------------------- */
  useEffect(() => {
    if (!keyboard) return;
    const onKey = (event: KeyboardEvent) => {
      // Used already by what has the focus: ↓ on a row of choices goes to the next choice.
      if (event.defaultPrevented) return;
      if (isTypingTarget(event.target) || event.ctrlKey || event.metaKey || event.altKey) return;
      // These listen on `window`, so they fired straight through an open dialog: Enter in a
      // drawer also opened the row under this table's cursor, and j/k moved a selection
      // nobody could see behind the scrim. A component that listens globally has to ask
      // globally whether it is still the thing being typed at.
      if (anOverlayIsOpen()) return;
      const asked = rowKey(event.key, { target: event.target, cursor, rows: visible.length });
      if (asked === null) return;
      if ("open" in asked) {
        if (!onRowClick) return;
        event.preventDefault();
        onRowClick(visible[asked.open]);
        return;
      }
      if (asked.move !== null) {
        event.preventDefault();
        // The button pressed last still has the focus. Moving on to the rows lets go of it, or the
        // Enter that means to open a row would press it again.
        if (pressesItself(document.activeElement)) (document.activeElement as HTMLElement).blur();
      }
      setCursor(asked.move);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [keyboard, visible, cursor, onRowClick]);

  useEffect(() => {
    if (cursor === null) return;
    scroller.current
      ?.querySelector<HTMLElement>(`[data-row-index="${cursor}"]`)
      ?.scrollIntoView({ block: "nearest" });
  }, [cursor]);

  /* ---- chips ------------------------------------------------------------ */
  const extraChipKeys = new Set((extraChips ?? []).map((chip) => chip.key));
  const chips: FilterChip[] = [
    ...(extraChips ?? []),
    ...activeFilterKeys
      .filter((key) => {
        if (extraChipKeys.has(key) || extraChipKeys.has(`col:${key}`)) return false;
        const column = columns.find((entry) => filterKeyOf(entry) === key);
        // When `extraChips` supplies canonical server chips (e.g. `health` fanning out to
        // liveness + 2FA + proxy, or date ranges + options), avoid duplicating `col:<key>`.
        if (column?.serverFilter && column?.omitAutoChip) return false;
        return true;
      })
      .map((key) => {
        const column = columns.find((entry) => filterKeyOf(entry) === key);
        const raw = filters[key];
        const options = optionsFor.get(key) ?? [];
        const label = (value: string) =>
          optionLabel(options.find((option) => optionValue(option) === value) ?? value);
        const parts = column?.filter === "multi" ? raw.split(",").filter(Boolean).map(label) : [label(raw)];
        const valueText =
          parts.length <= 2 ? parts.join(", ") : `${parts.slice(0, 2).join(", ")} +${parts.length - 2}`;
        return {
          key: `col:${key}`,
          label: String(column?.filterLabel ?? headerText(column?.header) ?? key),
          value: valueText,
          onRemove: () => setFilters({ ...filters, [key]: "" }),
        };
      }),
  ];

  const clearEverything = () => {
    setFilters({});
    // Through the typed path, so a keystroke still waiting on the debounce cannot land
    // after the clear and put the search back.
    onTypeSearch("");
    onClearAll?.();
  };

  const showTotals = totals && visibleColumns.some((column) => column.total);

  /* Where the selection bar floats, so it never sits on the sum or the foot strip.
   *
   * It floated a fixed 16px above the table's bottom edge — which is exactly where two other
   * things live: the totals row (`sticky bottom-0` in the scroll area once the rows overflow)
   * and the `footer` strip under it. Ticking rows on a table with totals hid the sum behind the
   * very bar that acts on those rows. The bar still prefers the bottom, over empty space or the
   * last rows; it rises above the foot strip always, and above the totals row only when it would
   * otherwise cover it, wherever that row happens to be. */
  const rootRef = useRef<HTMLDivElement>(null);
  const tfootRef = useRef<HTMLTableSectionElement>(null);
  const footerRef = useRef<HTMLDivElement>(null);
  const barRef = useRef<HTMLDivElement>(null);
  const [barBottom, setBarBottom] = useState(16);
  const barOpen = selectionBar && selectable && someSelected;
  useLayoutEffect(() => {
    if (!barOpen) return;
    const GAP = 16;
    const place = () => {
      const root = rootRef.current?.getBoundingClientRect();
      if (!root) return;
      let bottom = (footerRef.current?.offsetHeight ?? 0) + GAP;
      const foot = tfootRef.current?.getBoundingClientRect();
      if (foot && foot.height > 0) {
        const footBottom = root.bottom - foot.bottom;
        const footTop = root.bottom - foot.top;
        const barTop = bottom + (barRef.current?.offsetHeight ?? 40);
        if (bottom < footTop && barTop > footBottom) bottom = footTop + GAP / 2;
      }
      setBarBottom((current) => (Math.abs(current - bottom) > 0.5 ? bottom : current));
    };
    place();
    const observer = new ResizeObserver(place);
    for (const element of [rootRef.current, scroller.current, tfootRef.current, footerRef.current]) {
      if (element) observer.observe(element);
    }
    return () => observer.disconnect();
  }, [barOpen, showTotals, footer, visible.length, selected]);
  // The view menu counts towards "is there a toolbar?" only while it is drawn here. Portalled
  // away, a table with nothing else on the left would otherwise keep a 44px empty strip.
  const controlsInline = controls && !controlsPortal;
  const viewMenu = controls ? (
    <ViewMenu
      columns={columns}
      prefs={prefs}
      isHidden={isHidden}
      onPrefs={setPrefs}
      numbersAvailable
    />
  ) : null;
  const hasToolbar =
    searchable ||
    controlsInline ||
    !!title ||
    !!quick ||
    (filterPanel && filterable.length > 0) ||
    !!toolbar;
  const filtersActive = activeFilterKeys.length;
  /** Filters **this table** applied, as opposed to ones the parent turned into a request.
   *  Only these can be undone by clearing them here, which is what the empty state offers. */
  const clientFiltersActive = activeFilterKeys.filter(
    (key) => !serverFiltered || !columns.find((column) => filterKeyOf(column) === key)?.serverFilter,
  ).length;

  return (
    <div ref={rootRef} className="relative flex h-full min-h-0 flex-col" data-tour={tourId}>
      {/* ------------------------------------------------------------ toolbar */}
      {hasToolbar && (
        <div className="flex min-h-11 shrink-0 flex-wrap items-center gap-2 border-b border-line bg-surface px-3 py-1.5">
          {searchable && (
            <SearchInput
              value={typed}
              onChange={onTypeSearch}
              placeholder={searchPlaceholder}
              className="w-full sm:w-[220px] flex-1 sm:flex-initial min-w-[140px]"
              shortcut="/"
            />
          )}
          {quick && (
            <div className="overflow-x-auto scroll-x max-w-full">
              <Segmented value={quick.value} onChange={quick.onChange} options={quick.options} size="sm" />
            </div>
          )}
          {toolbarLeft}

          {filterPanel && filterable.length > 0 && (
            <Popover
              open={filtersOpen}
              onClose={() => setFiltersOpen(false)}
              width={320}
              anchor={
                <Button
                  size="sm"
                  active={filtersActive > 0}
                  onClick={() => setFiltersOpen((value) => !value)}
                  data-tour="table-filters"
                >
                  <Icon.SlidersHorizontal size={12} {...ICON} />
                  Filters
                  {filtersActive > 0 && (
                    <span className="rounded-control bg-accent px-1.5 text-2xs font-bold text-accent-ink">
                      {filtersActive}
                    </span>
                  )}
                </Button>
              }
            >
              <FiltersPanel
                columns={filterable}
                filters={filters}
                optionsFor={optionsFor}
                onChange={setFilters}
                onClose={() => setFiltersOpen(false)}
              />
            </Popover>
          )}

          {!quick && chips.length > 0 && <FilterChips chips={chips} onClear={clearEverything} />}

          <span className="ml-auto flex shrink-0 items-center gap-1.5 flex-wrap justify-end">
            {title && <span className="text-sm tabular-nums text-muted">{title}</span>}
            {toolbar}
            {/* Beside the count it changes, and left of *View* so the glyph stays the last
                thing on the bar it has been since §218. */}
            {onPageSize && pageSize && <RowsPerPage value={pageSize} onChange={onPageSize} />}
            {controlsInline && viewMenu}
          </span>
        </div>
      )}

      {/* Slim conditional active-filters strip rendered only when filters are active alongside quick tabs. */}
      {quick && chips.length > 0 && (
        <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-line bg-sunken px-3 py-1.5">
          <FilterChips chips={chips} onClear={clearEverything} />
        </div>
      )}

      {controlsPortal && viewMenu && createPortal(viewMenu, controlsPortal)}

      {/* -------------------------------------------------------------- table */}
      <div ref={scroller} onScroll={onScroll} className="table-scroll min-h-0 flex-1">
        {error && !loading ? (
          <ErrorState error={error} onRetry={onRetry} />
        ) : (
          <table
            className="w-full border-collapse"
            style={{ minWidth: tableMinWidth }}
            aria-busy={loading || undefined}
          >
            <thead className="thead sticky top-0 z-20">
              {hasGroups && (
                <tr>
                  {selectable && <th className="border-b border-line bg-surface" />}
                  {numbers && <th className="border-b border-line bg-surface" />}
                  {groupSpans(visibleColumns).map((span, index) => (
                    <th
                      key={`${span.label ?? "none"}-${index}`}
                      colSpan={span.count}
                      className={cx(
                        "border-b border-line bg-surface px-3 py-1 text-center text-xs font-medium",
                        span.label ? "text-faint" : "",
                      )}
                    >
                      {span.label ?? ""}
                    </th>
                  ))}
                  <th aria-hidden className={cx(spacer, "border-b border-line bg-surface")} />
                  {hasRight && <th className="border-b border-line bg-surface" />}
                </tr>
              )}

              <tr>
                {selectable && (
                  <th
                    className="sticky left-0 z-[6] border-b border-line bg-surface px-3"
                    style={{ width: CHECK_W }}
                  >
                    <Checkbox
                      ariaLabel="Select every row on this page"
                      checked={!!allSelected}
                      indeterminate={someSelected}
                      onChange={(next) => {
                        const copy = new Set(selected);
                        keys.forEach((key) => (next ? copy.add(key) : copy.delete(key)));
                        onSelectedChange!(copy);
                      }}
                    />
                  </th>
                )}

                {numbers && (
                  <Tooltip tip="Row number">
                    <th
                      style={{ left: selectable ? CHECK_W : 0, width: NUMBER_W }}
                      className="sticky z-[6] border-b border-line bg-surface px-2 text-right"
                    >
                      #
                    </th>
                  </Tooltip>
                )}

                {visibleColumns.map((column) => {
                  const sorted = sort?.key === column.key;
                  const canSort = !!(column.sortable && (column.value || column.sortValue));
                  const canFilter = !!(
                    column.filterCustom ||
                    column.filterTop ||
                    (column.filter && (column.value || column.filterValue))
                  );
                  const hasMenu = canSort || canFilter || !column.required;
                  const fk = filterKeyOf(column);
                  const filteredCount =
                    column.filterCount !== undefined
                      ? column.filterCount
                      : filters[fk]
                        ? filters[fk].split(",").filter(Boolean).length
                        : 0;
                  const filtered = filteredCount > 0;
                  return (
                    <Tooltip tip={column.title} key={column.key}>
                      <th
                        style={{
                          width: column.grow ? "auto" : column.width,
                          minWidth: column.width,
                          left: leftOffsets.get(column.key),
                        }}
                        // The sentence `column.title` carries lives here now, as the cell's own
                        // tooltip. It used to open every filter menu as a paragraph, which is a
                        // paragraph people stop reading — and on a sortable column it was lost
                        // entirely, because the label's tooltip said "Sort by …" instead.
                        className={cx(
                          "h-10 border-b border-line bg-surface px-3 py-0 font-semibold",
                          filtered && "border-b-2 border-b-accent",
                          ALIGN[column.align ?? "left"],
                          pinClass(column, true, "bg-surface"),
                          leftOffsets.has(column.key) && "z-[6]",
                        )}
                      >
                        <Popover
                          open={menuKey === column.key}
                          onClose={() => setMenuKey(null)}
                          align={column.align === "right" ? "right" : "left"}
                          width={column.filterWidth ?? 296}
                          className="inline-block"
                          anchor={
                            <span className="inline-flex items-center gap-1">
                              {/* The heading cell's own tooltip carries `column.title`; on a sortable
                                column the label covers most of that cell, so its tip says the
                                same and then what a click does. A label with no menu says nothing
                                of its own, and stays a plain disabled button. */}
                              <Tooltip
                                tip={
                                  canSort
                                    ? column.title
                                      ? `${column.title}\n\nClick to sort.`
                                      : `Sort by ${typeof column.header === "string" ? column.header : "this column"}`
                                    : undefined
                                }
                              >
                                <button
                                  type="button"
                                  disabled={!hasMenu}
                                  onClick={() =>
                                    canSort
                                      ? toggleSort(column)
                                      : setMenuKey(menuKey === column.key ? null : column.key)
                                  }
                                  className={cx(
                                    "press inline-flex items-center gap-1 whitespace-nowrap rounded-control px-1 py-0.5 -mx-1",
                                    hasMenu && "hover:bg-sunken",
                                    column.align === "right" && "flex-row-reverse",
                                  )}
                                >
                                  <span>{column.header}</span>
                                  {sorted &&
                                    (sort!.dir === "asc" ? (
                                      <Icon.ArrowUp size={12} {...ICON} className="shrink-0 text-accent" />
                                    ) : (
                                      <Icon.ArrowDown size={12} {...ICON} className="shrink-0 text-accent" />
                                    ))}
                                </button>
                              </Tooltip>
                              {hasMenu && (canFilter || !column.required) && (
                                <Tooltip
                                  tip={
                                    filtered
                                      ? `Filtered (${filteredCount}) — click to adjust filters or sort`
                                      : canFilter
                                        ? "Filter, sort, or hide column"
                                        : "Sort or hide this column"
                                  }
                                >
                                  {filtered ? (
                                    <button
                                      type="button"
                                      aria-label={`${typeof column.header === "string" ? column.header : "Column"} menu`}
                                      onClick={() => setMenuKey(menuKey === column.key ? null : column.key)}
                                      className="press inline-flex h-5 shrink-0 items-center gap-1 rounded-control border border-accent-line bg-accent-soft px-1.5 font-mono text-2xs font-semibold text-accent"
                                    >
                                      <Icon.Funnel size={10} {...ICON} />
                                      <span>{filteredCount}</span>
                                    </button>
                                  ) : (
                                    <button
                                      type="button"
                                      aria-label={`${typeof column.header === "string" ? column.header : "Column"} menu`}
                                      onClick={() => setMenuKey(menuKey === column.key ? null : column.key)}
                                      className={cx(
                                        "press inline-flex shrink-0 items-center justify-center rounded-control text-faint hover:bg-sunken hover:text-ink",
                                        canFilter ? "h-6 w-6" : "h-6 w-5",
                                        menuKey === column.key && "bg-sunken text-ink",
                                      )}
                                    >
                                      {canFilter ? (
                                        <Icon.Funnel size={11} {...ICON} />
                                      ) : (
                                        <Icon.ChevronDown size={11} {...ICON} />
                                      )}
                                    </button>
                                  )}
                                </Tooltip>
                              )}
                            </span>
                          }
                        >
                          <HeaderMenu
                            column={column}
                            filterValue={filters[fk] ?? ""}
                            filteredCount={filteredCount}
                            options={optionsFor.get(fk) ?? []}
                            canSort={canSort}
                            sortDir={sorted ? sort!.dir : null}
                            onSort={(dir) => toggleSort(column, dir)}
                            onFilter={(value) => setFilters({ ...filters, [fk]: value })}
                            onClose={() => setMenuKey(null)}
                            onHide={() => {
                              setPrefs({ ...prefs, hidden: [...prefs.hidden, column.key] });
                              setMenuKey(null);
                            }}
                          />
                        </Popover>
                      </th>
                    </Tooltip>
                  );
                })}

                {/* Soaks up whatever width the columns do not use.

                    Without it the browser hands the slack to whichever column will take
                    it, which on a matrix of fixed numeric columns is the label column —
                    the country name ends up marooned a long way from its numbers. Only
                    this cell is allowed to stretch, so every `width` a column declares is
                    the width it gets. It collapses to nothing when the columns already
                    fill the table, and to a scrollbar when they overflow it. */}
                <th aria-hidden className={cx(spacer, "border-b border-line bg-surface")} />

                {hasRight && (
                  <th
                    style={{ width: actionsWidth, minWidth: actionsWidth }}
                    data-tour="table-actions"
                    className={cx(
                      "sticky right-0 z-[6] border-b border-line bg-surface px-2 text-right text-xs font-medium text-faint",
                      scrollEdges.right && "pin-right-shadow",
                    )}
                  >
                    Actions
                  </th>
                )}
              </tr>
            </thead>

            <tbody
              className={cx(
                "transition-opacity duration-150",
                replacing && !loading && "pointer-events-none opacity-50",
              )}
              aria-busy={replacing || undefined}
            >
              {/* Loading draws placeholder rows on the table's own grid: the real heading, the
                  same columns at the same widths, the same row height. It used to swap the
                  whole table for seven generic bars with no heading and no checkbox column,
                  and the page jumped when the real one arrived (UI-UX §7: *skeletons matching
                  the final layout; no layout shift*). */}
              {loading && Array.from({ length: SKELETON_ROWS }, (_, index) => (
                <tr key={`skeleton-${index}`} aria-hidden className={cx("border-b border-line", rowHeight)}>
                  {selectable && (
                    <td className="sticky left-0 z-[5] bg-surface px-3">
                      <span className="inline-block h-3.5 w-3.5 rounded-sm align-middle shimmer" />
                    </td>
                  )}
                  {numbers && (
                    <td style={{ left: selectable ? CHECK_W : 0 }} className="sticky z-[5] bg-surface px-2" />
                  )}
                  {visibleColumns.map((column, col) => (
                    <td
                      key={column.key}
                      style={{
                        left: leftOffsets.get(column.key),
                        width: column.grow ? "auto" : column.width,
                        minWidth: column.width,
                      }}
                      className={cx(pad, "align-middle", ALIGN[column.align ?? "left"], pinClass(column, false, "bg-surface"))}
                    >
                      <span
                        className={cx(
                          "inline-block h-2.5 max-w-full rounded align-middle shimmer",
                          SKELETON_WIDTHS[(index + col) % SKELETON_WIDTHS.length],
                        )}
                      />
                    </td>
                  ))}
                  <td aria-hidden className={cx(spacer, "bg-surface")} />
                  {hasRight && <td className="sticky right-0 z-[5] bg-surface px-2" />}
                </tr>
              ))}
              {!loading && visible.map((row, index) => {
                const key = String(getKey(row));
                const isSelected = selectable && selected!.has(key);
                const isActive = activeKey !== undefined && activeKey !== null && String(activeKey) === key;
                const isCursor = cursor === index;
                const tone = rowTone?.(row);
                const zebra = prefs.striped && index % 2 === 1;
                const background = isSelected
                  ? "bg-accent-soft"
                  : isCursor || isActive
                    ? "bg-accent-soft"
                    : zebra
                      ? "bg-sunken"
                      : "bg-surface";
                return (
                  <tr
                    key={key}
                    data-row-index={index}
                    onClick={() => onRowClick?.(row)}
                    className={cx(
                      "border-b border-line",
                      rowHeight,
                      onRowClick && "cursor-pointer",
                      isSelected || isActive || isCursor ? "row-active" : cx("row-hover", zebra && "bg-sunken"),
                    )}
                  >
                    {selectable && (
                      <td
                        className={cx("sticky left-0 z-[5] px-3", background)}
                        onClick={(event) => event.stopPropagation()}
                      >
                        <Checkbox
                          ariaLabel={`Select ${rowLabel ? rowLabel(row) : `row ${slStart + index + 1}`}`}
                          checked={!!isSelected}
                          onChange={(next) => {
                            const copy = new Set(selected);
                            if (next) copy.add(key);
                            else copy.delete(key);
                            onSelectedChange!(copy);
                          }}
                        />
                      </td>
                    )}

                    {numbers && (
                      <td
                        style={{ left: selectable ? CHECK_W : 0 }}
                        className={cx(
                          "sticky z-[5] px-2 text-right font-mono text-xs tabular-nums",
                          background,
                          tone === "bad"
                            ? "font-semibold text-bad"
                            : tone === "warn"
                              ? "font-semibold text-warn"
                              : "text-faint",
                        )}
                      >
                        {slStart + index + 1}
                      </td>
                    )}

                    {visibleColumns.map((column) => (
                      <td
                        key={column.key}
                        style={{
                          left: leftOffsets.get(column.key),
                          width: column.grow ? "auto" : column.width,
                          minWidth: column.width,
                        }}
                        className={cx(
                          pad,
                          "align-middle text-base",
                          ALIGN[column.align ?? "left"],
                          column.ellipsis && "max-w-0 truncate",
                          pinClass(column, false, background),
                        )}
                      >
                        {column.render
                          ? column.render(row, index)
                          : (column.value?.(row) ?? <span className="text-faint">—</span>)}
                      </td>
                    ))}

                    <td aria-hidden className={cx(spacer, background)} />

                    {hasRight && (
                      <td
                        className={cx(
                          "sticky right-0 z-[5] px-2 text-right",
                          background,
                          scrollEdges.right && "pin-right-shadow",
                        )}
                        onClick={(event) => event.stopPropagation()}
                      >
                        <span className="inline-flex items-center justify-end gap-0.5">
                          {actions!(row)}
                        </span>
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>

            {/* The totals row is ruled off the way a ledger rules off a sum: a double rule
                above it. It is the one row on the screen that is arithmetic rather than a
                record, and the rule says so. */}
            {!loading && showTotals && visible.length > 0 && (
              <tfoot ref={tfootRef} className="sticky bottom-0 z-20">
                <tr>
                  {selectable && <td className="sticky left-0 z-[5] border-t-[3px] border-double border-line-strong bg-sunken px-3" />}
                  {numbers && (
                    <td
                      style={{ left: selectable ? CHECK_W : 0 }}
                      className="sticky z-[5] border-t-[3px] border-double border-line-strong bg-sunken px-2 text-right text-xs font-semibold text-faint"
                    >
                      Σ
                    </td>
                  )}
                  {visibleColumns.map((column) => (
                    <td
                      key={column.key}
                      style={{ left: leftOffsets.get(column.key) }}
                      className={cx(
                        pad,
                        "border-t-[3px] border-double border-line-strong bg-sunken text-sm font-semibold text-ink",
                        ALIGN[column.align ?? "left"],
                        leftOffsets.has(column.key) && "sticky z-[5]",
                      )}
                    >
                      {column.total?.(visible) ?? ""}
                    </td>
                  ))}
                  <td aria-hidden className={cx(spacer, "border-t-[3px] border-double border-line-strong bg-sunken")} />
                  {hasRight && <td className="sticky right-0 z-[5] border-t-[3px] border-double border-line-strong bg-sunken" />}
                </tr>
              </tfoot>
            )}
          </table>
        )}

        {!loading && !error && visible.length === 0 &&
          /* "Clear a filter" is only honest about filters this table can clear. A view emptied
             by a client-side one now gets that offer too — it used to fall through to the
             parent's "no accounts yet", which is a different and wrong sentence. */
          ((clientFiltersActive > 0 || (search && !serverSearched)) ? (
            <EmptyState
              title="No row matches"
              hint="Clear a filter or the search to widen the view."
              icon={<Icon.FunnelX size={16} {...ICON} />}
              compact
              action={
                <Button size="sm" onClick={clearEverything}>
                  <Icon.X size={11} {...ICON} />
                  Clear filters
                </Button>
              }
            />
          ) : (
            (empty ?? <EmptyState title="Nothing here yet" compact />)
          ))}
      </div>

      {footer && (
        <div
          ref={footerRef}
          className="shrink-0 border-t border-line bg-surface px-3 py-1.5 text-xs text-muted sm:px-4"
        >
          {typeof footer === "function" ? footer({ visible, selected: selected ?? new Set() }) : footer}
        </div>
      )}

      {/* --------------------------------------------------------- selection */}
      {selectionBar && selectable && someSelected && (
        <div
          ref={barRef}
          className="slide-up absolute left-1/2 z-30 flex max-w-[calc(100%-24px)] -translate-x-1/2 flex-wrap items-center justify-center gap-2 rounded-float border border-line bg-raised px-3 py-2 shadow-pop sm:justify-start"
          style={{ bottom: barBottom }}
        >
          <span className="flex items-center gap-1.5 pl-1 pr-2 text-sm font-semibold text-ink">
            <span className="flex h-5 min-w-5 items-center justify-center rounded-control bg-accent px-1.5 text-xs text-accent-ink">
              {selected!.size}
            </span>
            selected
          </span>
          {selectionNote?.(selected!)}
          <span className="h-5 w-px bg-line" />
          {selectionActions?.(selected!)}
          <IconButton size="sm" label="Clear the selection" onClick={() => onSelectedChange!(new Set())}>
            <Icon.X size={12} {...ICON} />
          </IconButton>
        </div>
      )}
    </div>
  );
}

/** Where a column's filter is stored. Its own key unless it says otherwise. */
function filterKeyOf<T>(column: Column<T>): string {
  return column.filterKey ?? column.key;
}

function headerText(header: ReactNode): string | undefined {
  return typeof header === "string" || typeof header === "number" ? String(header) : undefined;
}

/** Consecutive columns sharing a `group` become one spanning heading. */
function groupSpans<T>(columns: Column<T>[]): { label?: string; count: number }[] {
  const out: { label?: string; count: number }[] = [];
  for (const column of columns) {
    const last = out[out.length - 1];
    if (last && last.label === column.group) last.count += 1;
    else out.push({ label: column.group, count: 1 });
  }
  return out;
}

/* ================================================================ header menu */

function HeaderMenu<T>({
  column,
  filterValue,
  filteredCount,
  options,
  canSort,
  sortDir,
  onSort,
  onFilter,
  onClose,
  onHide,
}: {
  column: Column<T>;
  filterValue: string;
  filteredCount: number;
  options: Option[];
  canSort: boolean;
  sortDir: "asc" | "desc" | null;
  onSort: (dir: "asc" | "desc") => void;
  onFilter: (value: string) => void;
  onClose: () => void;
  onHide: () => void;
}) {
  const canStandardFilter = !!(column.filter && (column.value || column.filterValue));
  const hasFilterBody = !!(column.filterTop || column.filterCustom || canStandardFilter);
  const canClear = filteredCount > 0 || Boolean(filterValue);

  const handleClear = () => {
    if (column.onClearFilter) column.onClearFilter();
    else onFilter("");
  };

  return (
    <div className="py-1.5">
      <div className="flex items-center justify-between gap-2 border-b border-line px-3 pb-1.5">
        <span className="flex min-w-0 items-center gap-1.5">
          <span className="truncate text-xs font-semibold text-ink">
            {column.filterLabel ?? headerWords(column)}
          </span>
          {filteredCount > 0 && (
            <span className="rounded-control bg-accent-soft px-1.5 font-mono text-2xs font-semibold text-accent">
              {filteredCount}
            </span>
          )}
        </span>
        <span className="flex shrink-0 items-center gap-1.5">
          {canClear && (
            <button
              type="button"
              className="cursor-pointer text-xs text-accent hover:underline"
              onClick={handleClear}
            >
              Clear
            </button>
          )}
          <IconButton size="sm" label="Close" onClick={onClose}>
            <Icon.X size={11} {...ICON} />
          </IconButton>
        </span>
      </div>

      {canSort && (
        <div className="flex items-center gap-1 border-b border-line px-2.5 py-1.5">
          <button
            type="button"
            onClick={() => onSort("asc")}
            className={cx(
              "press flex flex-1 items-center justify-center gap-1 rounded-control border px-2 py-1 text-xs transition-colors",
              sortDir === "asc"
                ? "border-accent-line bg-accent-soft font-medium text-accent"
                : "border-line bg-sunken text-muted hover:text-ink",
            )}
          >
            <Icon.ArrowUp size={11} {...ICON} />
            <span>Asc</span>
          </button>
          <button
            type="button"
            onClick={() => onSort("desc")}
            className={cx(
              "press flex flex-1 items-center justify-center gap-1 rounded-control border px-2 py-1 text-xs transition-colors",
              sortDir === "desc"
                ? "border-accent-line bg-accent-soft font-medium text-accent"
                : "border-line bg-sunken text-muted hover:text-ink",
            )}
          >
            <Icon.ArrowDown size={11} {...ICON} />
            <span>Desc</span>
          </button>
        </div>
      )}

      {hasFilterBody && (
        <div className="space-y-2 px-2.5 py-2">
          {column.filterTop && (
            <div className={cx((column.filterCustom || canStandardFilter) && "border-b border-line pb-2")}>
              {column.filterTop({ close: onClose })}
            </div>
          )}
          {column.filterCustom ? (
            column.filterCustom({ close: onClose })
          ) : canStandardFilter ? (
            <FilterControl
              column={column}
              value={filterValue}
              options={options}
              onChange={onFilter}
              autoFocus
            />
          ) : null}
        </div>
      )}

      {!column.required && (
        <>
          {(canSort || hasFilterBody) && <MenuDivider />}
          <MenuItem icon={<Icon.EyeOff size={13} {...ICON} />} onClick={onHide}>
            Hide column
          </MenuItem>
        </>
      )}
    </div>
  );
}

/** A column's heading as words, for a control that needs to say which column it filters. */
function headerWords<T>(column: Column<T>): string {
  return typeof column.header === "string" ? column.header : column.key;
}

function FilterControl<T>({
  column,
  value,
  options,
  onChange,
  autoFocus,
}: {
  column: Column<T>;
  value: string;
  options: Option[];
  onChange: (value: string) => void;
  autoFocus?: boolean;
}) {
  const [filterSearch, setFilterSearch] = useState("");
  const [selectedOnly, setSelectedOnly] = useState(false);

  if (column.filter === "text") {
    return (
      <input
        autoFocus={autoFocus}
        value={value}
        placeholder="Contains…"
        aria-label={`${headerWords(column)} contains`}
        onChange={(event) => onChange(event.target.value)}
        className={cx(inputClass, "h-[28px] text-sm")}
      />
    );
  }

  if (column.filter === "select") {
    return (
      <div className="scroll-area max-h-56 space-y-0.5">
        {options.map((option) => {
          const key = optionValue(option);
          const active = value === key;
          const meta = typeof option === "string" ? null : option;
          return (
            <button
              key={key}
              type="button"
              onClick={() => onChange(active ? "" : key)}
              className={cx(
                "flex w-full cursor-pointer items-center gap-2 rounded-control px-2 py-1 text-left text-xs transition-colors hover:bg-sunken",
                active && "bg-accent-soft font-medium text-accent",
              )}
            >
              <span className="inline-flex w-3 shrink-0 items-center justify-center">
                {active && <Icon.Check size={12} {...ICON} className="text-accent" />}
              </span>
              {meta?.icon && <span className="shrink-0">{meta.icon}</span>}
              <span className="min-w-0 flex-1 truncate">{optionLabel(option)}</span>
              {meta?.count !== undefined && (
                <span className="shrink-0 font-mono text-2xs tabular-nums text-faint">
                  {meta.count.toLocaleString()}
                </span>
              )}
            </button>
          );
        })}
      </div>
    );
  }

  const chosen = new Set(value ? value.split(",").filter(Boolean) : []);
  const showSearch = options.length >= 5;
  const searchLower = filterSearch.trim().toLowerCase();
  const filteredOptions = options.filter((opt) => {
    const key = optionValue(opt);
    if (selectedOnly && !chosen.has(key)) return false;
    if (searchLower) {
      return (
        optionLabel(opt).toLowerCase().includes(searchLower) ||
        key.toLowerCase().includes(searchLower)
      );
    }
    return true;
  });

  const selectAll = () => {
    const copy = new Set(chosen);
    filteredOptions.forEach((opt) => copy.add(optionValue(opt)));
    onChange([...copy].join(","));
  };

  const clearSelection = () => {
    if (searchLower || selectedOnly) {
      const copy = new Set(chosen);
      filteredOptions.forEach((opt) => copy.delete(optionValue(opt)));
      onChange([...copy].join(","));
    } else {
      onChange("");
    }
    setSelectedOnly(false);
  };

  let lastGroup: string | undefined;

  return (
    <div className="space-y-1.5">
      {showSearch && (
        <div className="relative flex items-center">
          <Icon.Search size={12} {...ICON} className="pointer-events-none absolute left-2 text-faint" />
          <input
            autoFocus={autoFocus}
            value={filterSearch}
            placeholder="Search options…"
            onChange={(e) => setFilterSearch(e.target.value)}
            className={cx(inputClass, "h-[26px] pl-6 pr-6 text-xs py-0")}
          />
          {filterSearch && (
            <button
              type="button"
              aria-label="Clear option search"
              onClick={() => setFilterSearch("")}
              className="press absolute right-1.5 inline-flex h-4 w-4 items-center justify-center rounded-control text-faint hover:text-ink"
            >
              <Icon.X size={10} {...ICON} />
            </button>
          )}
        </div>
      )}

      {options.length > 2 && (
        <div className="flex items-center justify-between border-b border-line px-0.5 pb-1 text-2xs text-muted">
          <span className="tabular-nums">
            {chosen.size > 0 && !searchLower ? (
              <span className="font-medium text-accent">{chosen.size} selected</span>
            ) : searchLower ? (
              `${filteredOptions.length} of ${options.length}`
            ) : (
              `${options.length} options`
            )}
          </span>
          <span className="flex items-center gap-1.5">
            {chosen.size > 0 && options.length > 5 && (
              <>
                <button
                  type="button"
                  onClick={() => setSelectedOnly((v) => !v)}
                  className={cx(
                    "cursor-pointer hover:underline",
                    selectedOnly ? "font-semibold text-accent" : "text-muted",
                  )}
                >
                  {selectedOnly ? "Show all" : "Selected"}
                </button>
                <span>·</span>
              </>
            )}
            <button
              type="button"
              onClick={selectAll}
              className="cursor-pointer text-accent hover:underline"
            >
              All
            </button>
            <span>·</span>
            <button
              type="button"
              onClick={clearSelection}
              disabled={chosen.size === 0}
              className="cursor-pointer hover:underline disabled:opacity-40"
            >
              None
            </button>
          </span>
        </div>
      )}

      <div className="scroll-area max-h-56 space-y-0.5">
        {filteredOptions.length === 0 && (
          <p className="py-2 text-center text-xs text-faint">
            {options.length === 0 ? "Nothing to choose from." : "No matching options."}
          </p>
        )}
        {filteredOptions.map((option) => {
          const key = optionValue(option);
          const on = chosen.has(key);
          const meta = typeof option === "string" ? null : option;
          const showGroup = meta?.group && meta.group !== lastGroup;
          if (meta?.group) lastGroup = meta.group;
          return (
            <div key={key}>
              {showGroup && (
                <p className="mt-1.5 mb-0.5 px-1.5 text-2xs font-semibold text-faint">
                  {meta.group}
                </p>
              )}
              <label
                className={cx(
                  "flex min-h-7 cursor-pointer items-center gap-2 rounded-control px-2 py-1 text-xs transition-colors hover:bg-sunken",
                  on && "bg-accent-soft font-medium",
                )}
              >
                <Checkbox
                  checked={on}
                  onChange={(next) => {
                    const copy = new Set(chosen);
                    if (next) copy.add(key);
                    else copy.delete(key);
                    onChange([...copy].join(","));
                  }}
                />
                {meta?.icon && <span className="shrink-0">{meta.icon}</span>}
                <span className="min-w-0 flex-1 truncate text-ink">{optionLabel(option)}</span>
                {meta?.count !== undefined && (
                  <span className="shrink-0 font-mono text-2xs tabular-nums text-faint">
                    {meta.count.toLocaleString()}
                  </span>
                )}
              </label>
            </div>
          );
        })}
      </div>
    </div>
  );
}

/* ============================================================== filters panel */

function FiltersPanel<T>({
  columns,
  filters,
  optionsFor,
  onChange,
  onClose,
}: {
  columns: Column<T>[];
  filters: Record<string, string>;
  optionsFor: Map<string, Option[]>;
  onChange: (next: Record<string, string>) => void;
  onClose: () => void;
}) {
  const active = columns.filter((column) => filters[filterKeyOf(column)]).length;
  return (
    <div className="flex flex-col">
      <div className="flex items-center justify-between border-b border-line px-3 py-2">
        <span className="text-base font-semibold text-ink">Filters</span>
        <span className="flex items-center gap-1">
          {active > 0 && (
            <Button size="sm" variant="ghost" onClick={() => onChange({})}>
              Clear all
            </Button>
          )}
          <IconButton size="sm" label="Close" onClick={onClose}>
            <Icon.X size={12} {...ICON} />
          </IconButton>
        </span>
      </div>
      <div className="scroll-area max-h-[60vh] space-y-3 px-3 py-3">
        {columns.map((column, index) => (
          <div key={column.key}>
            <p className="mb-1 flex items-center justify-between text-sm font-medium text-muted">
              <span>{column.filterLabel ?? column.header}</span>
              {filters[filterKeyOf(column)] && (
                <button
                  type="button"
                  className="text-xs text-accent hover:underline"
                  onClick={() => onChange({ ...filters, [filterKeyOf(column)]: "" })}
                >
                  clear
                </button>
              )}
            </p>
            <FilterControl
              column={column}
              value={filters[filterKeyOf(column)] ?? ""}
              options={optionsFor.get(filterKeyOf(column)) ?? []}
              onChange={(value) => onChange({ ...filters, [filterKeyOf(column)]: value })}
              autoFocus={index === 0 && column.filter === "text"}
            />
          </div>
        ))}
      </div>
      <div className="flex items-center justify-between border-t border-line bg-sunken px-3 py-1.5 text-xs text-muted">
        <span>Filters apply as you type.</span>
        <Kbd>Esc</Kbd>
      </div>
    </div>
  );
}

/* =================================================================== view menu */

function ViewMenu<T>({
  columns,
  prefs,
  isHidden,
  onPrefs,
  numbersAvailable,
}: {
  columns: Column<T>[];
  prefs: Prefs;
  isHidden: (column: Column<T>) => boolean;
  onPrefs: (next: Prefs) => void;
  numbersAvailable?: boolean;
}) {
  const hiddenCount = columns.filter((column) => isHidden(column)).length;
  /** Hidden by the person, which is what the dot is for: a column the table itself starts
   *  without is nothing they did, and it is in the list all the same. */
  const hidByHand = columns.some((column) => isHidden(column) && !column.defaultHidden);
  return (
    <Dropdown
      width={250}
      trigger={({ open, toggle }) => (
        /* The glyph alone, on the operator's instruction (§218). Three columns of icons in
           one toolbar and one of them spelling itself out was the odd one; the tooltip and
           the `aria-label` still say the word, and a dot carries the one thing the word never
           did — that something is hidden. */
        <IconButton
          size="sm"
          label={hiddenCount > 0 ? `View · ${hiddenCount} hidden` : "View — columns, density, page size"}
          active={open}
          onClick={toggle}
          className="relative"
          data-tour="table-view"
        >
          <Icon.Columns size={14} {...ICON} />
          {hidByHand && (
            <span
              aria-hidden="true"
              className="absolute right-[3px] top-[3px] h-[5px] w-[5px] rounded-full bg-accent"
            />
          )}
        </IconButton>
      )}
    >
      {() => (
        <div className="py-1">
          <MenuLabel>Rows</MenuLabel>
          <MenuItem
            icon={<Icon.Density size={13} {...ICON} />}
            active={prefs.dense}
            checked={prefs.dense}
            onClick={() => onPrefs({ ...prefs, dense: !prefs.dense })}
            right={prefs.dense ? <Icon.Check size={12} {...ICON} /> : undefined}
          >
            Compact rows
          </MenuItem>
          <MenuItem
            icon={<Icon.Layers size={13} {...ICON} />}
            active={prefs.striped}
            checked={prefs.striped}
            onClick={() => onPrefs({ ...prefs, striped: !prefs.striped })}
            right={prefs.striped ? <Icon.Check size={12} {...ICON} /> : undefined}
          >
            Striped rows
          </MenuItem>
          {numbersAvailable && (
            <MenuItem
              icon={<Icon.Hash size={13} {...ICON} />}
              active={prefs.numbers}
              checked={prefs.numbers}
              onClick={() => onPrefs({ ...prefs, numbers: !prefs.numbers })}
              right={prefs.numbers ? <Icon.Check size={12} {...ICON} /> : undefined}
            >
              Row numbers
            </MenuItem>
          )}
          {/* *Rows per page* was here from §218 until 2026-09-15, when the operator asked for
              it on the bar instead — see `RowsPerPage`. It is not in both places on purpose. */}
          <MenuDivider />
          <MenuLabel>Columns</MenuLabel>
          <div className="scroll-area max-h-64 pb-1">
            {columns.map((column) => {
              const shown = !isHidden(column);
              return (
                <MenuItem
                  key={column.key}
                  checked={shown}
                  disabled={column.required}
                  icon={
                    shown ? (
                      <Icon.Check size={12} {...ICON} className="text-accent" />
                    ) : (
                      <span className="inline-block w-3" />
                    )
                  }
                  onClick={() => {
                    if (column.required) return;
                    if (shown) {
                      onPrefs({
                        ...prefs,
                        hidden: [...prefs.hidden, column.key],
                        shown: prefs.shown.filter((key) => key !== column.key),
                      });
                    } else {
                      onPrefs({
                        ...prefs,
                        hidden: prefs.hidden.filter((key) => key !== column.key),
                        shown:
                          column.defaultHidden
                            ? [...prefs.shown, column.key]
                            : prefs.shown,
                      });
                    }
                  }}
                >
                  <span className={column.required ? "text-faint" : undefined}>
                    {headerText(column.header) ?? column.key}
                  </span>
                </MenuItem>
              );
            })}
          </div>
          {(prefs.hidden.length > 0 || prefs.shown.length > 0) && (
            <button
              type="button"
              onClick={() => onPrefs({ ...prefs, hidden: [], shown: [] })}
              className="press w-full border-t border-line px-2.5 py-2 text-left text-sm text-accent"
            >
              Reset columns
            </button>
          )}
        </div>
      )}
    </Dropdown>
  );
}

/* ================================================================= pagination */

/** What *Rows* offers, at the operator's request (2026-09-15): 50 · 100 · 200 · All.
 *
 *  25 went. It was the smallest page on a screen whose tables are read fifty rows at a time,
 *  and nobody had chosen it since the control was built.
 *
 *  **`ALL_ROWS` is a real number, not a sentinel**, because everything downstream of it — the
 *  URL, the query key, the server's `page_size` — is a number, and a sentinel would have to be
 *  translated back into one at each. It is the ceiling `inventory.list_accounts` clamps to, so
 *  *All* means all on any table this installation has: 1,157 accounts against a 2,000 ceiling.
 *  A table past the ceiling shows the first 2,000 and its pager says there is more, which is
 *  the one honest way for a control called *All* to run out. */
const ALL_ROWS = 2000;
const PAGE_SIZES = [50, 100, 200, ALL_ROWS];

/** How a page size reads on the control. */
function pageSizeLabel(size: number): string {
  return size >= ALL_ROWS ? "All" : String(size);
}

/** *Rows* — on the toolbar, at the top right, beside *View*.
 *
 *  §218 moved this into the **View** menu, on the reasoning that rows-per-page is a view
 *  preference and belonged with density and striping. In use it turned out to be the one item
 *  under that glyph an operator reaches for repeatedly, and burying a repeated action two
 *  clicks deep is exactly the friction the standing brief is about. So it comes back out —
 *  **out of the menu, not in both places**, because a control with two homes is a control
 *  whose state you have to go and check. */
export function RowsPerPage({ value, onChange }: { value: number; onChange: (next: number) => void }) {
  return (
    <select
      aria-label="Rows per page"
      title="Rows per page"
      value={value}
      onChange={(event) => onChange(Number(event.target.value))}
      className={cx(
        selectClass,
        "h-[26px] !w-[56px] !px-1.5 !pr-3.5 text-xs font-mono font-medium tabular-nums cursor-pointer",
      )}
    >
      {/* A size the page is already on but that is not offered — a `?page_size=` typed into
          the URL, or a size retired from the list — still has to be selectable, or the
          control would silently re-page the table on first render. */}
      {[...new Set([...PAGE_SIZES, value])]
        .sort((a, b) => a - b)
        .map((size) => (
          <option key={size} value={size}>
            {pageSizeLabel(size)}
          </option>
        ))}
    </select>
  );
}

/** The page stepper alone — icons, and the page it is on. For a toolbar, beside **View**.
 *
 *  `Pagination` puts the range, the rows-per-page select and the stepper in one strip, which
 *  is right at the foot of a table and too much for its top corner. This is the half an
 *  operator reaches for while working down a list; :func:`PageRange` is the half that answers
 *  "how much is there", and belongs in the footer where it already was. */
export function PageStepper({
  page,
  pages,
  onPage,
  always,
  firstLast = false,
}: {
  page: number;
  /** `undefined` while the total is still on its way: it reads `page / –` and steps nowhere
   *  forward, rather than leaving the toolbar to close up and reopen around it. */
  pages: number | undefined;
  onPage: (next: number) => void;
  /** Draw it on a single-page table too, greyed and reading `1 / 1`.
   *
   *  Asked for by the operator (§218), who found it on the Sold tab and not on *Active*
   *  and read the absence as the control being missing rather than as there being nowhere to
   *  go. A control that moves around between tabs of one table costs more than a pair of dead
   *  arrows does. */
  always?: boolean;
  /** Render First / Last page buttons on either side of Prev / Next. */
  firstLast?: boolean;
}) {
  if (pages !== undefined && pages <= 1 && !always) return null;
  return (
    <span className="flex items-center gap-0.5">
      {firstLast && (
        <IconButton size="sm" label="First page" disabled={page <= 1} onClick={() => onPage(1)}>
          <Icon.ChevronsLeft size={13} {...ICON} />
        </IconButton>
      )}
      <IconButton size="sm" label="Previous page" disabled={page <= 1} onClick={() => onPage(page - 1)}>
        <Icon.ChevronLeft size={13} {...ICON} />
      </IconButton>
      <span className="px-1.5 text-xs font-mono tabular-nums text-muted">
        {page} / {pages ?? "–"}
      </span>
      <IconButton
        size="sm"
        label="Next page"
        disabled={pages === undefined || page >= pages}
        onClick={() => onPage(page + 1)}
      >
        <Icon.ChevronRight size={13} {...ICON} />
      </IconButton>
      {firstLast && (
        <IconButton
          size="sm"
          label="Last page"
          disabled={pages === undefined || page >= pages}
          onClick={() => pages !== undefined && onPage(pages)}
        >
          <Icon.ChevronsRight size={13} {...ICON} />
        </IconButton>
      )}
    </span>
  );
}

/** `1–2 of 2 accounts` — where you are and how much is left, without the controls. */
export function PageRange({
  page,
  total,
  pageSize,
  unit = "row",
  units,
}: {
  page: number;
  total: number;
  pageSize?: number;
  unit?: string;
  /** The plural, where adding an `s` does not make one. */
  units?: string;
}) {
  const first = total === 0 ? 0 : (page - 1) * (pageSize ?? 0) + 1;
  const last = pageSize ? Math.min(page * pageSize, total) : total;
  return (
    <span className="tabular-nums">
      {pageSize && total > (pageSize ?? 0) ? `${first.toLocaleString()}–${last.toLocaleString()} of ` : ""}
      {total.toLocaleString()} {total === 1 ? unit : (units ?? `${unit}s`)}
    </span>
  );
}

export function Pagination({
  page,
  pages,
  total,
  onPage,
  pageSize,
  onPageSize,
  unit = "row",
  units,
}: {
  page: number;
  pages: number;
  total: number;
  onPage: (next: number) => void;
  pageSize?: number;
  onPageSize?: (next: number) => void;
  unit?: string;
  /** The plural, where adding an `s` does not make one. The Users page footer read
   *  "0–0 of 0 persons" beside its own header saying "0 people". */
  units?: string;
}) {
  const first = total === 0 ? 0 : (page - 1) * (pageSize ?? 0) + 1;
  const last = pageSize ? Math.min(page * pageSize, total) : total;

  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <span className="flex items-center gap-3 tabular-nums">
        {/* The range, not just the page: "51–100 of 1,204" tells you where you are and how
            much is left, which "page 2 of 25" does not. */}
        <span>
          {pageSize ? `${first.toLocaleString()}–${last.toLocaleString()} of ` : ""}
          {total.toLocaleString()} {total === 1 ? unit : (units ?? `${unit}s`)}
        </span>

        {onPageSize && pageSize && (
          <span className="flex items-center gap-1">
            <span className="text-faint">Rows</span>
            <div className="w-[76px]">
              <select
                value={pageSize}
                aria-label="Rows per page"
                onChange={(event) => onPageSize(Number(event.target.value))}
                className={cx(selectClass, "h-[24px] px-1.5 text-xs")}
              >
                {[...new Set([...PAGE_SIZES, pageSize])]
                  .sort((a, b) => a - b)
                  .map((size) => (
                    <option key={size} value={size}>
                      {pageSizeLabel(size)}
                    </option>
                  ))}
              </select>
            </div>
          </span>
        )}
      </span>

      <div className="flex items-center gap-0.5">
        <IconButton size="sm" label="First page" disabled={page <= 1} onClick={() => onPage(1)}>
          <Icon.ChevronsLeft size={13} {...ICON} />
        </IconButton>
        <Button variant="ghost" size="sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>
          <Icon.ChevronLeft size={13} {...ICON} />
          Prev
        </Button>
        <span className="px-1.5 text-xs tabular-nums text-faint">
          {page} / {pages}
        </span>
        <Button variant="ghost" size="sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>
          Next
          <Icon.ChevronRight size={13} {...ICON} />
        </Button>
        <IconButton size="sm" label="Last page" disabled={page >= pages} onClick={() => onPage(pages)}>
          <Icon.ChevronsRight size={13} {...ICON} />
        </IconButton>
      </div>
    </div>
  );
}
