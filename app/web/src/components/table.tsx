/**
 * One table, used by every screen.
 *
 * Seven tables were drifting apart — different paddings, different empty states, sorting on
 * three of them, filters on none. This is the single implementation; a screen supplies only
 * its columns.
 *
 * What it does, and why each part earns its place:
 *
 * * **SL column.** A stable row number, offset by the page, so "the fourth one" is a thing
 *   two people can say to each other.
 * * **Sortable headers**, with the arrow always faintly there. A control that only appears
 *   on hover is a control most people never find.
 * * **A filter row inside the header.** Per column, sitting where the column is, rather than
 *   a bank of controls above the table you have to map onto columns yourself. Text columns
 *   get a box; enumerated ones get a select built from the values actually present.
 * * **A pinned first column.** The matrices grow a column per buyer, so the country has to
 *   stay put while the prices scroll under it.
 * * **A totals row.** The sum of what is on screen, in the footer, aligned under its column.
 *   Reading a column of money and adding it up by eye is not a thing anyone should do.
 * * **Density, striping and column visibility**, remembered per table. A wide matrix wants
 *   stripes and compact rows; a six-column list does not.
 * * **A sticky header over an internal scroll.** The page does not move; the rows do.
 *
 * Sorting and filtering are client-side by default. Pass `sort`/`onSortChange` or
 * `filters`/`onFiltersChange` to drive them from the server — which is what a server-paged
 * screen must do, because filtering one page of fifty is not filtering.
 */

import type { ReactNode } from "react";
import { useEffect, useMemo, useState } from "react";

import * as Icon from "./icons";
import { ICON } from "./icons";
import {
  Button,
  Checkbox,
  Dropdown,
  EmptyState,
  ErrorState,
  IconButton,
  MenuItem,
  SkeletonRows,
  cx,
  inputClass,
  selectClass,
} from "./ui";

export type Align = "left" | "right" | "center";

export type Column<T> = {
  key: string;
  header: ReactNode;
  /** Fixed width. Give one to every column holding a number or a pill. */
  width?: string;
  align?: Align;
  /** The comparable, filterable value. Without it a column cannot sort or filter. */
  value?: (row: T) => string | number | null | undefined;
  /** What is drawn. Defaults to `value`. */
  render?: (row: T, index: number) => ReactNode;
  sortable?: boolean;
  filter?: "text" | "select";
  /** Fixed choices for a select filter; otherwise built from the rows present. */
  options?: string[];
  title?: string;
  /** Hide below this breakpoint, so a narrow window drops detail instead of scrolling. */
  hideBelow?: "sm" | "md" | "lg" | "xl";
  /** Keep visible while the table scrolls sideways. At most one column should ask. */
  pin?: boolean;
  /** A footer cell — usually a sum. Given every row currently displayed. */
  total?: (rows: T[]) => ReactNode;
  /** A heading spanning this and its neighbours, drawn above the header row. */
  group?: string;
  /** Never offer to hide this one. */
  required?: boolean;
};

export type SortState = { key: string; dir: "asc" | "desc" } | null;

const HIDE = {
  sm: "hidden sm:table-cell",
  md: "hidden md:table-cell",
  lg: "hidden lg:table-cell",
  xl: "hidden xl:table-cell",
} as const;

const ALIGN: Record<Align, string> = {
  left: "text-left",
  right: "text-right",
  center: "text-center",
};

/** Per-table preferences, remembered. Density and striping are personal and stable; which
 *  columns someone hides is the most personal of the three. */
type Prefs = { dense: boolean; striped: boolean; hidden: string[] };

function loadPrefs(id: string | undefined, fallback: Prefs): Prefs {
  if (!id) return fallback;
  try {
    const raw = localStorage.getItem(`tgsell.table.${id}`);
    return raw ? { ...fallback, ...(JSON.parse(raw) as Partial<Prefs>) } : fallback;
  } catch {
    return fallback;
  }
}

export function DataTable<T>({
  id,
  rows,
  columns,
  getKey,
  loading,
  error,
  onRetry,
  empty,
  sl = true,
  slStart = 0,
  onRowClick,
  rowTone,
  selected,
  onSelectedChange,
  selectionActions,
  sort: controlledSort,
  onSortChange,
  filters: controlledFilters,
  onFiltersChange,
  showFilters = true,
  dense: denseDefault = false,
  striped: stripedDefault = false,
  controls = true,
  totals,
  title,
  footer,
}: {
  /** Stable id, so density, striping and hidden columns are remembered for this table. */
  id?: string;
  rows: T[];
  columns: Column<T>[];
  getKey: (row: T) => string | number;
  loading?: boolean;
  error?: unknown;
  onRetry?: () => void;
  empty?: ReactNode;
  sl?: boolean;
  /** Offset for server paging, so page 2 starts at 51 rather than 1. */
  slStart?: number;
  onRowClick?: (row: T) => void;
  rowTone?: (row: T) => "bad" | "warn" | undefined;
  selected?: Set<string>;
  onSelectedChange?: (next: Set<string>) => void;
  /** Buttons for the bar that replaces the toolbar while rows are selected. */
  selectionActions?: (selected: Set<string>) => ReactNode;
  sort?: SortState;
  onSortChange?: (next: SortState) => void;
  filters?: Record<string, string>;
  onFiltersChange?: (next: Record<string, string>) => void;
  showFilters?: boolean;
  dense?: boolean;
  striped?: boolean;
  /** The density / stripes / columns menu above the table. */
  controls?: boolean;
  /** Draw the totals row. Only columns with a `total` contribute. */
  totals?: boolean;
  title?: ReactNode;
  footer?: ReactNode;
}) {
  const [prefs, setPrefs] = useState<Prefs>(() =>
    loadPrefs(id, { dense: denseDefault, striped: stripedDefault, hidden: [] }),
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

  const serverSorted = onSortChange !== undefined;
  const serverFiltered = onFiltersChange !== undefined;

  const sort = controlledSort !== undefined ? controlledSort : ownSort;
  const filters = controlledFilters ?? ownFilters;

  const setSort = (next: SortState) => (onSortChange ? onSortChange(next) : setOwnSort(next));
  const setFilters = (next: Record<string, string>) =>
    onFiltersChange ? onFiltersChange(next) : setOwnFilters(next);

  const visibleColumns = useMemo(
    () => columns.filter((column) => column.required || !prefs.hidden.includes(column.key)),
    [columns, prefs.hidden],
  );

  const filterable = visibleColumns.filter((column) => column.filter && column.value);
  const hasFilters = showFilters && filterable.length > 0;
  const activeFilters = Object.values(filters).filter(Boolean).length;
  const hasGroups = visibleColumns.some((column) => column.group);

  /** Options for a select filter, from the values actually present. Offering a choice that
   *  matches nothing is a small lie the operator has to test to disprove. */
  const optionsFor = useMemo(() => {
    const map = new Map<string, string[]>();
    for (const column of filterable) {
      if (column.filter !== "select") continue;
      if (column.options) {
        map.set(column.key, column.options);
        continue;
      }
      const seen = new Set<string>();
      for (const row of rows) {
        const value = column.value!(row);
        if (value !== null && value !== undefined && value !== "") seen.add(String(value));
      }
      map.set(column.key, [...seen].sort());
    }
    return map;
  }, [rows, filterable]);

  const visible = useMemo(() => {
    let out = rows;

    if (!serverFiltered && activeFilters) {
      out = out.filter((row) =>
        columns.every((column) => {
          const term = filters[column.key];
          if (!term || !column.value) return true;
          const value = column.value(row);
          const text = value === null || value === undefined ? "" : String(value);
          return column.filter === "select"
            ? text === term
            : text.toLowerCase().includes(term.toLowerCase());
        }),
      );
    }

    if (!serverSorted && sort) {
      const column = columns.find((entry) => entry.key === sort.key);
      if (column?.value) {
        const direction = sort.dir === "asc" ? 1 : -1;
        out = [...out].sort((a, b) => {
          const left = column.value!(a);
          const right = column.value!(b);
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
  }, [rows, columns, filters, sort, activeFilters, serverFiltered, serverSorted]);

  const toggleSort = (column: Column<T>) => {
    if (!column.sortable || !column.value) return;
    if (sort?.key !== column.key) setSort({ key: column.key, dir: "asc" });
    else if (sort.dir === "asc") setSort({ key: column.key, dir: "desc" });
    else setSort(null);
  };

  const selectable = !!selected && !!onSelectedChange;
  const keys = visible.map((row) => String(getKey(row)));
  const allSelected = selectable && keys.length > 0 && keys.every((key) => selected!.has(key));
  const someSelected = selectable && keys.some((key) => selected!.has(key));

  const pad = prefs.dense ? "px-2 py-[3px]" : "px-2.5 py-[6px]";

  /** Where a pinned column starts, once the gutter columns are accounted for. */
  const pinLeft = (selectable ? 30 : 0) + (sl ? 42 : 0);

  const stickyCell = (column: Column<T>, header: boolean) =>
    column.pin
      ? cx(
          "sticky z-10",
          header ? "" : "bg-surface",
          // The pinned column needs its own right-hand rule, or the columns sliding
          // beneath it appear to belong to it.
          "after:absolute after:inset-y-0 after:right-0 after:w-px after:bg-line",
        )
      : "";

  const showTotals = totals && visibleColumns.some((column) => column.total);

  if (loading) return <SkeletonRows rows={12} cols={Math.min(visibleColumns.length + 1, 7)} />;
  if (error) return <ErrorState error={error} onRetry={onRetry} />;

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* ------------------------------------------------------------ toolbar */}
      {(controls || title || (selectable && someSelected)) && (
        <div
          className={cx(
            "flex h-[32px] shrink-0 items-center justify-between gap-2 border-b border-line px-2.5",
            selectable && someSelected ? "bg-accent-soft" : "bg-sunken",
          )}
        >
          {selectable && someSelected ? (
            <>
              <span className="flex items-center gap-2 text-[12px] font-semibold text-accent">
                <Icon.Check size={13} {...ICON} />
                {selected!.size} selected
              </span>
              <div className="flex items-center gap-1.5">
                {selectionActions?.(selected!)}
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => onSelectedChange!(new Set())}
                  title="Clear the selection"
                >
                  <Icon.X size={11} {...ICON} />
                </Button>
              </div>
            </>
          ) : (
            <>
              <span className="flex min-w-0 items-center gap-2 text-[11.5px] text-muted">
                {title}
                {activeFilters > 0 && (
                  <button
                    type="button"
                    onClick={() => setFilters({})}
                    className="press inline-flex items-center gap-1 rounded bg-accent-soft px-1.5 py-[1px] text-[10.5px] font-semibold text-accent"
                  >
                    <Icon.Filter size={10} {...ICON} />
                    {activeFilters} filter{activeFilters === 1 ? "" : "s"}
                    <Icon.X size={10} {...ICON} />
                  </button>
                )}
                {sort && (
                  <button
                    type="button"
                    onClick={() => setSort(null)}
                    className="press inline-flex items-center gap-1 rounded bg-neutral-soft px-1.5 py-[1px] text-[10.5px] font-semibold text-neutral"
                  >
                    {sort.dir === "asc" ? (
                      <Icon.ArrowUp size={10} {...ICON} />
                    ) : (
                      <Icon.ArrowDown size={10} {...ICON} />
                    )}
                    {String(
                      columns.find((column) => column.key === sort.key)?.header ?? sort.key,
                    )}
                    <Icon.X size={10} {...ICON} />
                  </button>
                )}
              </span>

              {controls && (
                <div className="flex shrink-0 items-center gap-0.5">
                  <IconButton
                    size="sm"
                    label={prefs.dense ? "Comfortable rows" : "Compact rows"}
                    active={prefs.dense}
                    onClick={() => setPrefs({ ...prefs, dense: !prefs.dense })}
                  >
                    <Icon.Columns size={13} {...ICON} className="rotate-90" />
                  </IconButton>
                  <IconButton
                    size="sm"
                    label={prefs.striped ? "Plain rows" : "Striped rows"}
                    active={prefs.striped}
                    onClick={() => setPrefs({ ...prefs, striped: !prefs.striped })}
                  >
                    <Icon.Columns size={13} {...ICON} />
                  </IconButton>
                  <Dropdown
                    width={210}
                    trigger={({ open, toggle }) => (
                      <IconButton size="sm" label="Choose columns" active={open} onClick={toggle}>
                        <Icon.Eye size={13} {...ICON} />
                      </IconButton>
                    )}
                  >
                    {() => (
                      <>
                        <p className="border-b border-line px-2.5 py-1.5 text-[11px] font-semibold text-muted">
                          Columns
                        </p>
                        <div className="scroll-area max-h-64 py-0.5">
                          {columns.map((column) => {
                            const shown =
                              column.required || !prefs.hidden.includes(column.key);
                            return (
                              <MenuItem
                                key={column.key}
                                icon={
                                  shown ? (
                                    <Icon.Check size={12} {...ICON} className="text-accent" />
                                  ) : (
                                    <span className="inline-block w-3" />
                                  )
                                }
                                onClick={() => {
                                  if (column.required) return;
                                  setPrefs({
                                    ...prefs,
                                    hidden: shown
                                      ? [...prefs.hidden, column.key]
                                      : prefs.hidden.filter((key) => key !== column.key),
                                  });
                                }}
                              >
                                <span className={column.required ? "text-faint" : undefined}>
                                  {column.header}
                                </span>
                              </MenuItem>
                            );
                          })}
                        </div>
                        {prefs.hidden.length > 0 && (
                          <button
                            type="button"
                            onClick={() => setPrefs({ ...prefs, hidden: [] })}
                            className="press w-full border-t border-line px-2.5 py-1.5 text-left text-[11.5px] text-accent"
                          >
                            Show every column
                          </button>
                        )}
                      </>
                    )}
                  </Dropdown>
                </div>
              )}
            </>
          )}
        </div>
      )}

      {/* -------------------------------------------------------------- table */}
      <div className="scroll-area min-h-0 flex-1">
        <table className="w-full border-collapse">
          <thead className="thead sticky top-0 z-20">
            {hasGroups && (
              <tr>
                {selectable && <th className="border-b border-line bg-sunken" />}
                {sl && <th className="border-b border-line bg-sunken" />}
                {groupSpans(visibleColumns).map((span, index) => (
                  <th
                    key={`${span.label ?? "none"}-${index}`}
                    colSpan={span.count}
                    className={cx(
                      "border-b border-line bg-sunken px-2.5 py-1 text-center",
                      span.label ? "text-faint" : "",
                    )}
                  >
                    {span.label ?? ""}
                  </th>
                ))}
              </tr>
            )}

            <tr>
              {selectable && (
                <th
                  className="sticky left-0 z-10 w-[30px] border-b border-line bg-sunken px-2 py-1.5"
                >
                  <Checkbox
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

              {sl && (
                <th
                  style={{ left: selectable ? 30 : 0 }}
                  className="sticky z-10 w-[42px] border-b border-line bg-sunken px-2 py-1.5 text-right"
                  title="Row number"
                >
                  SL
                </th>
              )}

              {visibleColumns.map((column) => {
                const sorted = sort?.key === column.key;
                const canSort = column.sortable && column.value;
                return (
                  <th
                    key={column.key}
                    style={{
                      width: column.width,
                      left: column.pin ? pinLeft : undefined,
                    }}
                    title={column.title}
                    className={cx(
                      "border-b border-line bg-sunken px-2.5 py-1.5",
                      ALIGN[column.align ?? "left"],
                      column.hideBelow && HIDE[column.hideBelow],
                      column.pin && "sticky z-10",
                      canSort && "cursor-pointer select-none hover:text-ink",
                    )}
                    onClick={() => toggleSort(column)}
                    aria-sort={
                      sorted ? (sort!.dir === "asc" ? "ascending" : "descending") : undefined
                    }
                  >
                    <span
                      className={cx(
                        "inline-flex items-center gap-1",
                        column.align === "right" && "flex-row-reverse",
                        sorted && "text-accent",
                      )}
                    >
                      {column.header}
                      {column.title && (
                        <Icon.Help size={10} {...ICON} className="shrink-0 text-faint" />
                      )}
                      {canSort && (
                        // Always drawn, faintly. A control that appears only on hover is a
                        // control most people never find.
                        <span className={sorted ? "text-accent" : "text-faint opacity-50"}>
                          {sorted ? (
                            sort!.dir === "asc" ? (
                              <Icon.ArrowUp size={10} {...ICON} />
                            ) : (
                              <Icon.ArrowDown size={10} {...ICON} />
                            )
                          ) : (
                            <Icon.ArrowUpDown size={10} {...ICON} />
                          )}
                        </span>
                      )}
                    </span>
                  </th>
                );
              })}
            </tr>

            {hasFilters && (
              <tr>
                {selectable && (
                  <th className="sticky left-0 z-10 border-b border-line bg-surface px-2 py-1" />
                )}
                {sl && (
                  <th
                    style={{ left: selectable ? 30 : 0 }}
                    className="sticky z-10 border-b border-line bg-surface px-1 py-1 text-right"
                  >
                    {activeFilters > 0 && (
                      <button
                        type="button"
                        title="Clear every column filter"
                        onClick={() => setFilters({})}
                        className="press rounded p-0.5 text-faint hover:text-bad"
                      >
                        <Icon.X size={11} {...ICON} />
                      </button>
                    )}
                  </th>
                )}
                {visibleColumns.map((column) => (
                  <th
                    key={column.key}
                    style={{ left: column.pin ? pinLeft : undefined }}
                    className={cx(
                      "border-b border-line bg-surface px-1 py-1 font-normal",
                      column.hideBelow && HIDE[column.hideBelow],
                      column.pin && "sticky z-10",
                    )}
                  >
                    {column.filter === "text" && column.value && (
                      <input
                        value={filters[column.key] ?? ""}
                        placeholder="…"
                        onChange={(event) =>
                          setFilters({ ...filters, [column.key]: event.target.value })
                        }
                        className={cx(
                          inputClass,
                          "h-[22px] px-1.5 text-[11px] normal-case tracking-normal",
                        )}
                      />
                    )}
                    {column.filter === "select" && column.value && (
                      <select
                        value={filters[column.key] ?? ""}
                        onChange={(event) =>
                          setFilters({ ...filters, [column.key]: event.target.value })
                        }
                        className={cx(
                          selectClass,
                          "h-[22px] px-1 text-[11px] normal-case tracking-normal",
                        )}
                      >
                        <option value="">All</option>
                        {(optionsFor.get(column.key) ?? []).map((option) => (
                          <option key={option} value={option}>
                            {option.replace(/_/g, " ")}
                          </option>
                        ))}
                      </select>
                    )}
                  </th>
                ))}
              </tr>
            )}
          </thead>

          <tbody>
            {visible.map((row, index) => {
              const key = String(getKey(row));
              const isSelected = selectable && selected!.has(key);
              const tone = rowTone?.(row);
              const zebra = prefs.striped && index % 2 === 1;
              return (
                <tr
                  key={key}
                  onClick={() => onRowClick?.(row)}
                  className={cx(
                    "border-b border-line",
                    onRowClick && "cursor-pointer",
                    isSelected ? "bg-accent-soft" : cx("row-hover", zebra && "bg-sunken"),
                  )}
                >
                  {selectable && (
                    <td
                      className={cx("sticky left-0 z-10 px-2", isSelected ? "" : "bg-surface")}
                      onClick={(event) => event.stopPropagation()}
                    >
                      <Checkbox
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

                  {sl && (
                    <td
                      style={{ left: selectable ? 30 : 0 }}
                      className={cx(
                        "sticky z-10 px-2 text-right text-[11px] tabular-nums",
                        isSelected ? "" : "bg-surface",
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
                      style={{ left: column.pin ? pinLeft : undefined }}
                      className={cx(
                        pad,
                        "align-middle text-[12.5px]",
                        ALIGN[column.align ?? "left"],
                        column.hideBelow && HIDE[column.hideBelow],
                        column.pin && stickyCell(column, false),
                        column.pin && isSelected && "bg-accent-soft",
                      )}
                    >
                      {column.render
                        ? column.render(row, index)
                        : (column.value?.(row) ?? <span className="text-faint">—</span>)}
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>

          {showTotals && visible.length > 0 && (
            <tfoot className="sticky bottom-0 z-20">
              <tr>
                {selectable && (
                  <td className="sticky left-0 z-10 border-t border-line-strong bg-sunken px-2" />
                )}
                {sl && (
                  <td
                    style={{ left: selectable ? 30 : 0 }}
                    className="sticky z-10 border-t border-line-strong bg-sunken px-2 text-right text-[10px] font-semibold uppercase tracking-wide text-faint"
                  >
                    Σ
                  </td>
                )}
                {visibleColumns.map((column) => (
                  <td
                    key={column.key}
                    style={{ left: column.pin ? pinLeft : undefined }}
                    className={cx(
                      pad,
                      "border-t border-line-strong bg-sunken text-[12px] font-semibold text-ink",
                      ALIGN[column.align ?? "left"],
                      column.hideBelow && HIDE[column.hideBelow],
                      column.pin && "sticky z-10",
                    )}
                  >
                    {column.total?.(visible) ?? ""}
                  </td>
                ))}
              </tr>
            </tfoot>
          )}
        </table>

        {visible.length === 0 &&
          (activeFilters > 0 && !serverFiltered ? (
            <EmptyState
              title="No row matches these filters"
              hint="Clear a column filter to widen the view."
              icon={<Icon.Filter size={16} {...ICON} />}
              compact
              action={
                <Button size="sm" onClick={() => setFilters({})}>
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
        <div className="shrink-0 border-t border-line bg-sunken px-3 py-1.5 text-[11px] text-muted">
          {footer}
        </div>
      )}
    </div>
  );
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

/* ================================================================= pagination */

const PAGE_SIZES = [25, 50, 100, 200];

export function Pagination({
  page,
  pages,
  total,
  onPage,
  pageSize,
  onPageSize,
  unit = "row",
}: {
  page: number;
  pages: number;
  total: number;
  onPage: (next: number) => void;
  pageSize?: number;
  onPageSize?: (next: number) => void;
  unit?: string;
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
          {total.toLocaleString()} {unit}
          {total === 1 ? "" : "s"}
        </span>

        {onPageSize && pageSize && (
          <span className="flex items-center gap-1">
            <span className="text-faint">Rows</span>
            <div className="w-[62px]">
              <select
                value={pageSize}
                onChange={(event) => onPageSize(Number(event.target.value))}
                className={cx(selectClass, "h-[22px] px-1 text-[11px]")}
              >
                {PAGE_SIZES.map((size) => (
                  <option key={size} value={size}>
                    {size}
                  </option>
                ))}
              </select>
            </div>
          </span>
        )}
      </span>

      <div className="flex items-center gap-0.5">
        <IconButton
          size="sm"
          label="First page"
          disabled={page <= 1}
          onClick={() => onPage(1)}
        >
          <Icon.ChevronsLeft size={13} {...ICON} />
        </IconButton>
        <Button variant="ghost" size="sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>
          <Icon.ChevronLeft size={13} {...ICON} />
          Prev
        </Button>
        <span className="px-1.5 text-[11px] tabular-nums text-faint">
          {page} / {pages}
        </span>
        <Button
          variant="ghost"
          size="sm"
          disabled={page >= pages}
          onClick={() => onPage(page + 1)}
        >
          Next
          <Icon.ChevronRight size={13} {...ICON} />
        </Button>
        <IconButton
          size="sm"
          label="Last page"
          disabled={page >= pages}
          onClick={() => onPage(pages)}
        >
          <Icon.ChevronsRight size={13} {...ICON} />
        </IconButton>
      </div>
    </div>
  );
}
