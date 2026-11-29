/**
 * Helpers embedded inside Inventory column header menus (multi-state pool/fate picker,
 * date range filters) and compact page-header tools (Smart Presets & Saved Views).
 *
 * All filtering controls live inside their column header menus (`DataTable` `HeaderMenu`)
 * rather than in a separate filter bar above the table.
 */

import { useState, type ReactNode } from "react";

import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { Button, Checkbox, IconButton, Popover, cx, inputClass } from "../../components/ui";
import {
  BUILTIN_PRESETS,
  loadSavedViews,
  saveViews,
  type SavedView,
} from "./inventoryFilters";

export type MultiStateItem = {
  value: string;
  label: string;
  group: "Pool" | "Fates & Waiting";
  dot: string;
  count: number;
};

export function toneDot(colorClass: string): ReactNode {
  return <span aria-hidden="true" className={cx("inline-block h-2 w-2 rounded-full", colorClass)} />;
}

/** Compact date-range filter section embedded inside Registered, Imported, and Sold column headers. */
export function DateRangeFilter({
  label,
  from,
  to,
  onFrom,
  onTo,
  onQuick,
}: {
  label: string;
  from: string;
  to: string;
  onFrom: (value: string) => void;
  onTo: (value: string) => void;
  onQuick: (days: number | null) => void;
}) {
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-muted">{label}</span>
        <span className="flex items-center gap-1">
          {(
            [
              { label: "Today", days: 0 },
              { label: "3d", days: 3 },
              { label: "7d", days: 7 },
              { label: "30d", days: 30 },
            ] as const
          ).map((q) => (
            <button
              key={q.label}
              type="button"
              onClick={() => onQuick(q.days)}
              className="cursor-pointer rounded-control border border-line bg-surface px-1.5 py-0.5 text-2xs font-medium text-muted hover:border-line-strong hover:text-ink"
            >
              {q.label}
            </button>
          ))}
          {(from || to) && (
            <button
              type="button"
              onClick={() => onQuick(null)}
              className="cursor-pointer px-1 text-2xs text-accent hover:underline"
            >
              Clear
            </button>
          )}
        </span>
      </div>
      <div className="grid grid-cols-2 gap-1.5">
        <input
          type="date"
          aria-label={`${label} from`}
          value={from}
          onChange={(e) => onFrom(e.target.value)}
          className={cx(inputClass, "h-7 px-2 text-xs font-mono tabular-nums")}
        />
        <input
          type="date"
          aria-label={`${label} to`}
          value={to}
          onChange={(e) => onTo(e.target.value)}
          className={cx(inputClass, "h-7 px-2 text-xs font-mono tabular-nums")}
        />
      </div>
    </div>
  );
}

/**
 * Multi-select Account Pool & Fate grid rendered at the top of the `Status & Readiness`
 * column header popover so operators can combine multiple states (e.g. Held + Active Stock)
 * directly from the column header.
 */
export function MultiStateFilter({
  options,
  selected,
  onChange,
}: {
  options: MultiStateItem[];
  selected: string[];
  onChange: (next: string[]) => void;
}) {
  const chosen = new Set(selected);
  const groups = (["Pool", "Fates & Waiting"] as const)
    .map((group) => ({
      group,
      items: options.filter((o) => o.group === group),
    }))
    .filter((entry) => entry.items.length > 0);

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-muted">Pools & fates (multi-select)</span>
        {selected.length > 0 && (
          <button
            type="button"
            onClick={() => onChange([])}
            className="cursor-pointer text-2xs text-accent hover:underline"
          >
            All states
          </button>
        )}
      </div>
      <div className="space-y-2">
        {groups.map(({ group, items }) => (
          <div key={group} className="space-y-1">
            <p className="text-2xs font-semibold text-faint">{group}</p>
            <div className="grid grid-cols-2 gap-1">
              {items.map((item) => {
                const on = chosen.has(item.value);
                return (
                  <label
                    key={item.value}
                    className={cx(
                      "flex min-w-0 cursor-pointer items-center gap-1.5 rounded-control border px-1.5 py-1 text-xs transition-colors",
                      on
                        ? "border-accent-line bg-accent-soft font-medium text-ink"
                        : "border-transparent bg-sunken text-ink hover:border-line",
                    )}
                  >
                    <Checkbox
                      checked={on}
                      onChange={(checked) => {
                        const copy = new Set(chosen);
                        if (checked) copy.add(item.value);
                        else copy.delete(item.value);
                        onChange([...copy]);
                      }}
                    />
                    {toneDot(item.dot)}
                    <span className="min-w-0 flex-1 truncate">{item.label}</span>
                    <span className="shrink-0 font-mono text-2xs tabular-nums text-faint">
                      {item.count.toLocaleString()}
                    </span>
                  </label>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

/** Compact Smart Presets + Saved Views menu for `PageHeader` `actions`. */
export function InventoryViewsMenu({
  params,
  onChange,
}: {
  params: URLSearchParams;
  onChange: (next: URLSearchParams) => void;
}) {
  const [open, setOpen] = useState(false);
  const [savedViews, setSavedViews] = useState<SavedView[]>(() => loadSavedViews());
  const [newViewName, setNewViewName] = useState("");

  const applyViewParams = (target: URLSearchParams) => {
    const next = new URLSearchParams(target);
    const run = params.get("run");
    const size = params.get("size");
    if (run) next.set("run", run);
    if (size) next.set("size", size);
    onChange(next);
    setOpen(false);
  };

  const saveCurrentView = () => {
    const trimmed = newViewName.trim();
    if (!trimmed) return;
    const clean = new URLSearchParams(params);
    clean.delete("page");
    clean.delete("run");
    const entry: SavedView = {
      id: `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`,
      name: trimmed,
      query: clean.toString(),
    };
    const next = [entry, ...savedViews.filter((v) => v.name.toLowerCase() !== trimmed.toLowerCase())].slice(0, 15);
    setSavedViews(next);
    saveViews(next);
    setNewViewName("");
  };

  const removeSavedView = (id: string) => {
    const next = savedViews.filter((v) => v.id !== id);
    setSavedViews(next);
    saveViews(next);
  };

  return (
    <Popover
      open={open}
      onClose={() => setOpen(false)}
      width={310}
      align="right"
      anchor={
        <Button
          size="sm"
          active={open}
          onClick={() => setOpen((v) => !v)}
          title="One-click filter presets and your saved views"
          className="gap-1.5"
        >
          <Icon.Sparkles size={13} {...ICON} className="text-accent" />
          <span>Views</span>
          {savedViews.length > 0 && (
            <span className="font-mono text-2xs tabular-nums text-faint">{savedViews.length}</span>
          )}
          <Icon.ChevronDown size={11} {...ICON} className="shrink-0 text-faint" />
        </Button>
      }
    >
      <div className="space-y-2.5 p-2.5">
        <div className="flex items-center justify-between border-b border-line pb-1.5">
          <span className="text-xs font-semibold text-ink">Quick presets & saved views</span>
          <IconButton size="sm" label="Close" onClick={() => setOpen(false)}>
            <Icon.X size={11} {...ICON} />
          </IconButton>
        </div>

        <div className="space-y-1">
          <p className="px-1 text-2xs font-semibold tracking-wide text-faint">Smart presets</p>
          {BUILTIN_PRESETS.map((preset) => (
            <button
              key={preset.id}
              type="button"
              onClick={() => applyViewParams(preset.build())}
              className="flex w-full cursor-pointer flex-col rounded-control px-2 py-1.5 text-left transition-colors hover:bg-sunken"
            >
              <span className="text-xs font-medium text-ink">{preset.name}</span>
              <span className="text-2xs text-faint">{preset.description}</span>
            </button>
          ))}
        </div>

        <div className="space-y-1.5 border-t border-line pt-2">
          <p className="px-1 text-2xs font-semibold tracking-wide text-faint">Saved views</p>
          <form
            className="flex items-center gap-1.5"
            onSubmit={(e) => {
              e.preventDefault();
              saveCurrentView();
            }}
          >
            <input
              type="text"
              value={newViewName}
              onChange={(e) => setNewViewName(e.target.value)}
              placeholder="Name current filter view…"
              className={cx(inputClass, "h-7 flex-1 px-2 text-xs")}
            />
            <Button size="sm" type="submit" disabled={!newViewName.trim()} className="h-7 px-2 text-xs">
              <Icon.Plus size={12} {...ICON} />
              Save
            </Button>
          </form>

          {savedViews.length === 0 ? (
            <p className="px-1 py-1 text-2xs text-faint">
              Save your current column filter combination to jump back to it in one click.
            </p>
          ) : (
            <div className="scroll-area max-h-36 space-y-0.5 overflow-y-auto">
              {savedViews.map((view) => (
                <div
                  key={view.id}
                  className="flex items-center justify-between gap-1 rounded-control px-2 py-1 hover:bg-sunken"
                >
                  <button
                    type="button"
                    onClick={() => applyViewParams(new URLSearchParams(view.query))}
                    className="min-w-0 flex-1 cursor-pointer truncate text-left text-xs font-medium text-ink hover:text-accent"
                  >
                    {view.name}
                  </button>
                  <IconButton
                    size="sm"
                    label={`Delete view ${view.name}`}
                    onClick={() => removeSavedView(view.id)}
                  >
                    <Icon.Trash size={11} {...ICON} />
                  </IconButton>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </Popover>
  );
}
