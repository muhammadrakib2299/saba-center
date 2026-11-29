/**
 * Inventory's multi-select filter bar — server-backed, disjunctive facets, date ranges,
 * quick presets, saved views, and CSV export of the current filtered set.
 */

import { useMemo, useState } from "react";

import {
  api,
  type AccountFacets,
  type AccountQuery,
  type AccountStats,
  type FacetOption,
} from "../../api/client";
import { countryName } from "../../components/countries";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { BLOCKER_LABEL } from "../../components/readiness";
import { MultiSelectFilter, type Option } from "../../components/table";
import { Button, Flag, IconButton, Popover, cx, inputClass } from "../../components/ui";
import {
  BUILTIN_PRESETS,
  activeFilterCount,
  applyMultiStates,
  loadSavedViews,
  readFilterState,
  saveViews,
  setMultiParam,
  type SavedView,
} from "./inventoryFilters";

const LIVENESS_META: Record<string, { label: string; dot: string }> = {
  alive: { label: "Alive (working)", dot: "bg-good" },
  unknown: { label: "Unchecked", dot: "bg-faint" },
  dead: { label: "Dead (revoked)", dot: "bg-bad" },
  banned: { label: "Banned", dot: "bg-bad" },
};

const TWOFA_META: Record<string, { label: string; dot: string }> = {
  none: { label: "No 2FA password", dot: "bg-good" },
  stored: { label: "Password held", dot: "bg-info" },
  gap: { label: "Missing password", dot: "bg-warn" },
  wall: { label: "Never signed in (wall)", dot: "bg-bad" },
};

const PROXY_HEALTH_META: Record<string, { label: string; dot: string }> = {
  ok: { label: "Exit up", dot: "bg-good" },
  degraded: { label: "Exit degraded", dot: "bg-warn" },
  dead: { label: "Exit down", dot: "bg-bad" },
  unknown: { label: "Exit unchecked", dot: "bg-faint" },
  none: { label: "No proxy assigned", dot: "bg-faint" },
};

const PROXY_PROVIDER_LABEL: Record<string, string> = {
  nodemaven: "NodeMaven",
  kookeey: "Kookeey",
  other: "Custom / Other",
  none: "No proxy",
};

const REG_OUTCOME_LABEL: Record<string, string> = {
  registered: "Fresh signup",
  adopted: "Adopted session",
  "2fa": "2FA set",
  "2fa_workable": "2FA workable",
  unknown: "Unknown outcome",
};

const SALE_STATUS_META: Record<string, { label: string; dot: string }> = {
  verified: { label: "Verified (paid)", dot: "bg-good" },
  waiting: { label: "Pending confirmation", dot: "bg-warn" },
  refused: { label: "Refused / disputed", dot: "bg-bad" },
  blocked: { label: "Blocked by buyer", dot: "bg-bad" },
};

function toneDot(colorClass: string) {
  return <span aria-hidden="true" className={cx("inline-block h-2 w-2 rounded-full", colorClass)} />;
}

function facetCountMap(list: FacetOption[] | undefined): Map<string, number> {
  const m = new Map<string, number>();
  for (const item of list ?? []) m.set(item.value, item.count);
  return m;
}

function isoDaysAgo(days: number): string {
  const d = new Date(Date.now() - days * 86_400_000);
  return d.toISOString().slice(0, 10);
}

export function InventoryFilterBar({
  params,
  onChange,
  facets,
  stats,
  query,
  viewingSold,
  onClearAll,
}: {
  params: URLSearchParams;
  onChange: (next: URLSearchParams) => void;
  facets: AccountFacets | undefined;
  stats: AccountStats | undefined;
  query: AccountQuery;
  viewingSold: boolean;
  onClearAll: () => void;
}) {
  const state = useMemo(() => readFilterState(params), [params]);
  const filterCount = useMemo(() => activeFilterCount(params), [params]);

  /* ---- 1. Multi-state selection ------------------------------------------ */
  const selectedStates = useMemo(() => {
    const out: string[] = [];
    for (const a of state.availability) {
      if (a === "quarantined" && state.undispositioned) out.push("set_aside");
      else if (a === "locked_2fa" && state.twofaWaiting) continue;
      else out.push(a);
    }
    if (state.twofaWaiting) out.push("twofa_waiting");
    for (const d of state.disposition) out.push(`disp_${d}`);
    return out;
  }, [state.availability, state.disposition, state.undispositioned, state.twofaWaiting]);

  const stateOptions = useMemo<Option[]>(() => {
    const mix = stats?.by_availability ?? {};
    const dispo = stats?.by_disposition ?? {};
    const fatedSum =
      (dispo.frozen ?? 0) +
      (dispo.banned ?? 0) +
      (dispo.dead ?? 0) +
      (dispo.deleted ?? 0) +
      (dispo.waiting ?? 0) +
      (dispo.duplicate ?? 0);
    const setAsideCount = Math.max(0, (mix.quarantined ?? 0) - fatedSum);
    const twofaWaitingCount = (mix.locked_2fa ?? 0) + (dispo.waiting ?? 0);

    const pool: Option[] = [
      { value: "sellable", label: "Active Stock", group: "Pool", icon: toneDot("bg-good"), count: mix.sellable ?? 0 },
      { value: "unverified", label: "Unverified", group: "Pool", icon: toneDot("bg-faint"), count: mix.unverified ?? 0 },
      { value: "held", label: "Held back", group: "Pool", icon: toneDot("bg-warn"), count: mix.held ?? 0 },
      { value: "offered", label: "Offered (in run)", group: "Pool", icon: toneDot("bg-info"), count: mix.offered ?? 0 },
      { value: "sold", label: "Sold", group: "Pool", icon: toneDot("bg-accent"), count: mix.sold ?? 0 },
      { value: "set_aside", label: "Set aside", group: "Pool", icon: toneDot("bg-bad"), count: setAsideCount },
    ];
    const fates: Option[] = [
      { value: "twofa_waiting", label: "2FA Waiting", group: "Fates & Waiting", icon: toneDot("bg-warn"), count: twofaWaitingCount },
      { value: "disp_frozen", label: "Frozen", group: "Fates & Waiting", icon: toneDot("bg-info"), count: dispo.frozen ?? 0 },
      { value: "disp_banned", label: "Banned", group: "Fates & Waiting", icon: toneDot("bg-bad"), count: dispo.banned ?? 0 },
      { value: "disp_dead", label: "Dead", group: "Fates & Waiting", icon: toneDot("bg-bad"), count: dispo.dead ?? 0 },
      { value: "disp_deleted", label: "Deleted", group: "Fates & Waiting", icon: toneDot("bg-faint"), count: dispo.deleted ?? 0 },
      { value: "disp_duplicate", label: "Duplicate", group: "Fates & Waiting", icon: toneDot("bg-warn"), count: dispo.duplicate ?? 0 },
    ];
    const picked = new Set(selectedStates);
    return [...pool, ...fates].filter((o) => {
      if (typeof o === "string") return true;
      return (o.count ?? 0) > 0 || picked.has(o.value);
    });
  }, [stats, selectedStates]);

  /* ---- 2. Country (server-wide disjunctive facets) ----------------------- */
  const countryOptions = useMemo<Option[]>(() => {
    const out: Option[] = [];
    const seen = new Set<string>();
    for (const item of facets?.countries ?? []) {
      const code = item.value.toLowerCase();
      seen.add(code);
      if (code === "ambiguous") {
        out.push({
          value: "ambiguous",
          label: "No country / Ambiguous",
          icon: <Icon.Globe size={12} {...ICON} className="text-faint" />,
          count: item.count,
        });
      } else {
        out.push({
          value: code,
          label: `${countryName(code)} (${code.toUpperCase()})`,
          icon: <Flag iso={code} size={14} />,
          count: item.count,
        });
      }
    }
    for (const selected of state.country) {
      if (seen.has(selected)) continue;
      out.push(
        selected === "ambiguous"
          ? {
              value: "ambiguous",
              label: "No country / Ambiguous",
              icon: <Icon.Globe size={12} {...ICON} className="text-faint" />,
              count: 0,
            }
          : {
              value: selected,
              label: `${countryName(selected)} (${selected.toUpperCase()})`,
              icon: <Flag iso={selected} size={14} />,
              count: 0,
            },
      );
    }
    return out;
  }, [facets?.countries, state.country]);

  /* ---- 3. Readiness & Blockers ------------------------------------------- */
  const blockerOptions = useMemo<Option[]>(() => {
    const out: Option[] = [];
    const seen = new Set<string>();
    for (const item of facets?.blockers ?? []) {
      seen.add(item.value);
      out.push({
        value: item.value,
        label: item.value === "ready" ? "Ready to sell now" : BLOCKER_LABEL[item.value] ?? item.label,
        group: item.value === "ready" ? "Sellable" : "Blocked by",
        icon: toneDot(item.value === "ready" ? "bg-good" : "bg-warn"),
        count: item.count,
      });
    }
    for (const b of state.blocker) {
      if (seen.has(b)) continue;
      out.push({
        value: b,
        label: b === "ready" ? "Ready to sell now" : BLOCKER_LABEL[b] ?? b.replace(/_/g, " "),
        group: b === "ready" ? "Sellable" : "Blocked by",
        icon: toneDot(b === "ready" ? "bg-good" : "bg-warn"),
        count: 0,
      });
    }
    return out;
  }, [facets?.blockers, state.blocker]);

  /* ---- 4. Health, 2FA & Check Freshness ---------------------------------- */
  const healthSelected = useMemo(() => {
    const out: string[] = [];
    for (const l of state.liveness) out.push(`live:${l}`);
    for (const t of state.twofa) out.push(`twofa:${t}`);
    if (state.stale) out.push(`stale:${state.stale}`);
    return out;
  }, [state.liveness, state.twofa, state.stale]);

  const healthOptions = useMemo<Option[]>(() => {
    const liveMap = facetCountMap(facets?.liveness);
    const twofaMap = facetCountMap(facets?.twofa);
    const staleCounts: Record<"fresh" | "stale", number> = {
      fresh: facets?.fresh_count ?? 0,
      stale: facets?.stale_count ?? 0,
    };
    const out: Option[] = [];
    for (const [key, meta] of Object.entries(LIVENESS_META)) {
      const count = liveMap.get(key) ?? 0;
      if (count > 0 || state.liveness.includes(key)) {
        out.push({ value: `live:${key}`, label: meta.label, group: "Liveness", icon: toneDot(meta.dot), count });
      }
    }
    for (const [key, meta] of Object.entries(TWOFA_META)) {
      const count = twofaMap.get(key) ?? 0;
      if (count > 0 || state.twofa.includes(key)) {
        out.push({ value: `twofa:${key}`, label: meta.label, group: "Cloud password (2FA)", icon: toneDot(meta.dot), count });
      }
    }
    for (const [key, label, dot] of [
      ["fresh", "Fresh check", "bg-good"],
      ["stale", "Stale check", "bg-warn"],
    ] as const) {
      const count = staleCounts[key];
      if (count > 0 || state.stale === key) {
        out.push({ value: `stale:${key}`, label, group: "Verification freshness", icon: toneDot(dot), count });
      }
    }
    return out;
  }, [facets?.liveness, facets?.twofa, facets?.fresh_count, facets?.stale_count, state.liveness, state.twofa, state.stale]);

  const onHealthChange = (values: string[]) => {
    const next = new URLSearchParams(params);
    next.delete("page");
    next.delete("liveness");
    next.delete("twofa");
    next.delete("has_2fa");
    next.delete("twofa_wall");
    next.delete("stale");
    const stalePicked: string[] = [];
    for (const token of values) {
      if (token.startsWith("live:")) next.append("liveness", token.slice(5));
      else if (token.startsWith("twofa:")) next.append("twofa", token.slice(6));
      else if (token.startsWith("stale:")) stalePicked.push(token.slice(6));
    }
    // If the user ticks both Fresh and Stale, keep whichever they just added (or clear if both).
    if (stalePicked.length === 1) {
      next.set("stale", stalePicked[0] === "stale" ? "true" : "false");
    } else if (stalePicked.length === 2) {
      const added = stalePicked.find((v) => v !== state.stale);
      if (added) next.set("stale", added === "stale" ? "true" : "false");
    }
    onChange(next);
  };

  /* ---- 5. Proxy & Exit --------------------------------------------------- */
  const proxySelected = useMemo(
    () => [
      ...state.proxyHealth.map((v) => `ph:${v}`),
      ...state.proxyProvider.map((v) => `pp:${v}`),
    ],
    [state.proxyHealth, state.proxyProvider],
  );

  const proxyOptions = useMemo<Option[]>(() => {
    const phMap = facetCountMap(facets?.proxy_health);
    const ppMap = facetCountMap(facets?.proxy_providers);
    const out: Option[] = [];
    for (const [key, meta] of Object.entries(PROXY_HEALTH_META)) {
      const count = phMap.get(key) ?? 0;
      if (count > 0 || state.proxyHealth.includes(key)) {
        out.push({ value: `ph:${key}`, label: meta.label, group: "Exit health", icon: toneDot(meta.dot), count });
      }
    }
    for (const [key, label] of Object.entries(PROXY_PROVIDER_LABEL)) {
      const count = ppMap.get(key) ?? 0;
      if (count > 0 || state.proxyProvider.includes(key)) {
        out.push({ value: `pp:${key}`, label, group: "Proxy provider", count });
      }
    }
    return out;
  }, [facets?.proxy_health, facets?.proxy_providers, state.proxyHealth, state.proxyProvider]);

  const onProxyChange = (values: string[]) => {
    const next = new URLSearchParams(params);
    next.delete("page");
    next.delete("proxy_health");
    next.delete("proxy_provider");
    for (const token of values) {
      if (token.startsWith("ph:")) next.append("proxy_health", token.slice(3));
      else if (token.startsWith("pp:")) next.append("proxy_provider", token.slice(3));
    }
    onChange(next);
  };

  /* ---- 6. Batch & Registration Outcome ----------------------------------- */
  const batchSelected = useMemo(
    () => [
      ...state.importIds.map((v) => `imp:${v}`),
      ...state.regOutcome.map((v) => `reg:${v}`),
    ],
    [state.importIds, state.regOutcome],
  );

  const batchOptions = useMemo<Option[]>(() => {
    const out: Option[] = [];
    const seenImp = new Set<string>();
    for (const item of facets?.imports ?? []) {
      seenImp.add(item.value);
      out.push({
        value: `imp:${item.value}`,
        label: item.label || `Batch #${item.value}`,
        group: "Import batch",
        count: item.count,
      });
    }
    for (const id of state.importIds) {
      if (!seenImp.has(id)) {
        out.push({ value: `imp:${id}`, label: `Batch #${id}`, group: "Import batch", count: 0 });
      }
    }
    const seenReg = new Set<string>();
    for (const item of facets?.reg_outcomes ?? []) {
      seenReg.add(item.value);
      out.push({
        value: `reg:${item.value}`,
        label: REG_OUTCOME_LABEL[item.value] ?? item.label,
        group: "Registration outcome",
        count: item.count,
      });
    }
    for (const r of state.regOutcome) {
      if (!seenReg.has(r)) {
        out.push({
          value: `reg:${r}`,
          label: REG_OUTCOME_LABEL[r] ?? r,
          group: "Registration outcome",
          count: 0,
        });
      }
    }
    return out;
  }, [facets?.imports, facets?.reg_outcomes, state.importIds, state.regOutcome]);

  const onBatchChange = (values: string[]) => {
    const next = new URLSearchParams(params);
    next.delete("page");
    next.delete("import");
    next.delete("import_id");
    next.delete("reg_outcome");
    for (const token of values) {
      if (token.startsWith("imp:")) next.append("import_id", token.slice(4));
      else if (token.startsWith("reg:")) next.append("reg_outcome", token.slice(4));
    }
    onChange(next);
  };

  /* ---- 7. Sold-contextual filters ---------------------------------------- */
  const showSoldFilters =
    viewingSold ||
    state.soldTo.length > 0 ||
    state.soldBy.length > 0 ||
    state.saleStatus.length > 0 ||
    Boolean(state.soldFrom || state.soldUntil);

  const soldToOptions = useMemo<Option[]>(() => {
    const seen = new Set<string>();
    const out: Option[] = (facets?.sold_to ?? []).map((item) => {
      seen.add(item.value);
      return { value: item.value, label: item.label, count: item.count };
    });
    for (const v of state.soldTo) {
      if (!seen.has(v)) out.push({ value: v, label: v, count: 0 });
    }
    return out;
  }, [facets?.sold_to, state.soldTo]);

  const soldByOptions = useMemo<Option[]>(() => {
    const seen = new Set<string>();
    const out: Option[] = (facets?.sold_by ?? []).map((item) => {
      seen.add(item.value);
      return { value: item.value, label: item.label, count: item.count };
    });
    for (const v of state.soldBy) {
      if (!seen.has(v)) out.push({ value: v, label: v, count: 0 });
    }
    return out;
  }, [facets?.sold_by, state.soldBy]);

  const saleStatusOptions = useMemo<Option[]>(() => {
    const map = facetCountMap(facets?.sale_status);
    return Object.entries(SALE_STATUS_META)
      .filter(([key]) => (map.get(key) ?? 0) > 0 || state.saleStatus.includes(key))
      .map(([key, meta]) => ({
        value: key,
        label: meta.label,
        icon: toneDot(meta.dot),
        count: map.get(key) ?? 0,
      }));
  }, [facets?.sale_status, state.saleStatus]);

  /* ---- 8. Notes & Date Ranges & Saved Views ------------------------------ */
  const [datesOpen, setDatesOpen] = useState(false);
  const [notesOpen, setNotesOpen] = useState(false);
  const [viewsOpen, setViewsOpen] = useState(false);
  const [savedViews, setSavedViews] = useState<SavedView[]>(() => loadSavedViews());
  const [newViewName, setNewViewName] = useState("");

  const activeDateRanges =
    (state.importedFrom || state.importedTo ? 1 : 0) +
    (state.registeredFrom || state.registeredTo ? 1 : 0) +
    (state.soldFrom || state.soldUntil ? 1 : 0);

  const setDateField = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    next.delete("page");
    if (value) next.set(key, value);
    else next.delete(key);
    onChange(next);
  };

  const setQuickRange = (fromKey: string, toKey: string, days: number | null) => {
    const next = new URLSearchParams(params);
    next.delete("page");
    if (days === null) {
      next.delete(fromKey);
      next.delete(toKey);
    } else {
      next.set(fromKey, isoDaysAgo(days));
      next.delete(toKey);
    }
    onChange(next);
  };

  const setNotesFilter = (value: "" | "yes" | "no") => {
    const next = new URLSearchParams(params);
    next.delete("page");
    if (value === "yes") next.set("has_notes", "true");
    else if (value === "no") next.set("has_notes", "false");
    else next.delete("has_notes");
    onChange(next);
    setNotesOpen(false);
  };

  const notesMap = useMemo(
    () =>
      new Map<string, number>([
        ["yes", facets?.with_notes_count ?? 0],
        ["no", facets?.without_notes_count ?? 0],
      ]),
    [facets?.with_notes_count, facets?.without_notes_count],
  );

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

  const applyViewParams = (target: URLSearchParams) => {
    const next = new URLSearchParams(target);
    // Preserve open run console and page size preference.
    const run = params.get("run");
    const size = params.get("size");
    if (run) next.set("run", run);
    if (size) next.set("size", size);
    onChange(next);
    setViewsOpen(false);
  };

  const exportHref = useMemo(() => api.accountsExportUrl(query), [query]);

  return (
    <>
      <MultiSelectFilter
        label="States"
        icon={<Icon.Layers size={12} {...ICON} />}
        options={stateOptions}
        selected={selectedStates}
        onChange={(next) => onChange(applyMultiStates(params, next))}
        width={256}
        title="Combine multiple account pools and fates at once"
      />

      <MultiSelectFilter
        label="Country"
        icon={<Icon.Globe size={12} {...ICON} />}
        options={countryOptions}
        selected={state.country}
        onChange={(next) => onChange(setMultiParam(params, "country", next, ["ambiguous"]))}
        width={280}
        title="Filter by one or more countries across all matching pages"
      />

      {!viewingSold && (
        <MultiSelectFilter
          label="Readiness"
          icon={<Icon.Ok size={12} {...ICON} />}
          options={blockerOptions}
          selected={state.blocker}
          onChange={(next) => onChange(setMultiParam(params, "blocker", next, ["ready"]))}
          width={276}
          title="Filter by ready-to-sell or specific readiness blockers"
        />
      )}

      {!viewingSold && (
        <MultiSelectFilter
          label="Health & 2FA"
          icon={<Icon.Shield size={12} {...ICON} />}
          options={healthOptions}
          selected={healthSelected}
          onChange={onHealthChange}
          width={276}
          title="Filter by Telegram liveness, cloud password state, and check freshness"
        />
      )}

      {!viewingSold && (
        <MultiSelectFilter
          label="Proxy"
          icon={<Icon.Wifi size={12} {...ICON} />}
          options={proxyOptions}
          selected={proxySelected}
          onChange={onProxyChange}
          width={256}
          title="Filter by exit proxy health and provider"
        />
      )}

      <MultiSelectFilter
        label="Batch & Age"
        icon={<Icon.Imports size={12} {...ICON} />}
        options={batchOptions}
        selected={batchSelected}
        onChange={onBatchChange}
        width={260}
        title="Filter by delivery import batch or registration outcome"
      />

      {showSoldFilters && (
        <>
          <MultiSelectFilter
            label="Buyer"
            icon={<Icon.Buyers size={12} {...ICON} />}
            options={soldToOptions}
            selected={state.soldTo}
            onChange={(next) => onChange(setMultiParam(params, "sold_to", next))}
            width={248}
            title="Filter sold accounts by buyer"
          />
          <MultiSelectFilter
            label="Seller"
            icon={<Icon.Profile size={12} {...ICON} />}
            options={soldByOptions}
            selected={state.soldBy}
            onChange={(next) => onChange(setMultiParam(params, "sold_by", next))}
            width={248}
            title="Filter sold accounts by connected seller account"
          />
          <MultiSelectFilter
            label="Payment"
            icon={<Icon.Money size={12} {...ICON} />}
            options={saleStatusOptions}
            selected={state.saleStatus}
            onChange={(next) => onChange(setMultiParam(params, "sale_status", next))}
            width={252}
            title="Filter sold accounts by buyer payment verification status"
          />
        </>
      )}

      {/* Date Ranges popover */}
      <Popover
        open={datesOpen}
        onClose={() => setDatesOpen(false)}
        width={330}
        anchor={
          <Button
            size="sm"
            active={datesOpen || activeDateRanges > 0}
            onClick={() => setDatesOpen((v) => !v)}
            title="Filter by imported, registered, or sold date range"
            className={cx(
              "h-[26px] gap-1.5 px-2 text-xs",
              activeDateRanges > 0 && "border-accent-line bg-accent-soft text-accent",
            )}
          >
            <Icon.Calendar size={12} {...ICON} />
            <span className="font-medium">Dates</span>
            {activeDateRanges > 0 && (
              <span className="font-mono font-semibold text-accent">· {activeDateRanges}</span>
            )}
            <Icon.ChevronDown size={11} {...ICON} className="shrink-0 text-faint" />
          </Button>
        }
      >
        <div className="space-y-3 p-3">
          <div className="flex items-center justify-between border-b border-line pb-1.5">
            <span className="text-xs font-semibold text-ink">Date ranges</span>
            <span className="flex items-center gap-2">
              {activeDateRanges > 0 && (
                <button
                  type="button"
                  className="cursor-pointer text-xs text-accent hover:underline"
                  onClick={() => {
                    const next = new URLSearchParams(params);
                    for (const k of [
                      "imported_from",
                      "imported_to",
                      "registered_from",
                      "registered_to",
                      "sold_from",
                      "sold_until",
                      "page",
                    ]) {
                      next.delete(k);
                    }
                    onChange(next);
                  }}
                >
                  Clear all
                </button>
              )}
              <IconButton size="sm" label="Close" onClick={() => setDatesOpen(false)}>
                <Icon.X size={11} {...ICON} />
              </IconButton>
            </span>
          </div>

          <DateRangeSection
            label="Imported"
            from={state.importedFrom}
            to={state.importedTo}
            onFrom={(v) => setDateField("imported_from", v)}
            onTo={(v) => setDateField("imported_to", v)}
            onQuick={(days) => setQuickRange("imported_from", "imported_to", days)}
          />

          <DateRangeSection
            label="Registered"
            from={state.registeredFrom}
            to={state.registeredTo}
            onFrom={(v) => setDateField("registered_from", v)}
            onTo={(v) => setDateField("registered_to", v)}
            onQuick={(days) => setQuickRange("registered_from", "registered_to", days)}
          />

          {showSoldFilters && (
            <DateRangeSection
              label="Sold"
              from={state.soldFrom}
              to={state.soldUntil}
              onFrom={(v) => setDateField("sold_from", v)}
              onTo={(v) => setDateField("sold_until", v)}
              onQuick={(days) => setQuickRange("sold_from", "sold_until", days)}
            />
          )}
        </div>
      </Popover>

      {/* Notes popover */}
      <Popover
        open={notesOpen}
        onClose={() => setNotesOpen(false)}
        width={210}
        anchor={
          <Button
            size="sm"
            active={notesOpen || Boolean(state.hasNotes)}
            onClick={() => setNotesOpen((v) => !v)}
            title="Filter by whether an account has notes"
            className={cx(
              "h-[26px] gap-1.5 px-2 text-xs",
              state.hasNotes && "border-accent-line bg-accent-soft text-accent",
            )}
          >
            <Icon.Document size={12} {...ICON} />
            <span className="font-medium">Notes</span>
            {state.hasNotes && (
              <span className="font-semibold text-accent">
                · {state.hasNotes === "yes" ? "Has note" : "None"}
              </span>
            )}
            <Icon.ChevronDown size={11} {...ICON} className="shrink-0 text-faint" />
          </Button>
        }
      >
        <div className="py-1.5">
          {(
            [
              { value: "", label: "All accounts", count: undefined },
              { value: "yes", label: "Has note", count: notesMap.get("yes") },
              { value: "no", label: "No note", count: notesMap.get("no") },
            ] as const
          ).map((item) => {
            const active = state.hasNotes === item.value;
            return (
              <button
                key={item.value || "all"}
                type="button"
                onClick={() => setNotesFilter(item.value)}
                className={cx(
                  "flex w-full cursor-pointer items-center justify-between gap-2 px-3 py-1.5 text-left text-xs hover:bg-sunken",
                  active ? "font-semibold text-accent" : "text-ink",
                )}
              >
                <span className="flex items-center gap-1.5">
                  {active ? <Icon.Check size={12} {...ICON} className="text-accent" /> : <span className="inline-block w-3" />}
                  {item.label}
                </span>
                {item.count !== undefined && (
                  <span className="font-mono text-2xs tabular-nums text-faint">
                    {item.count.toLocaleString()}
                  </span>
                )}
              </button>
            );
          })}
        </div>
      </Popover>

      {/* Right side: Saved views / Presets + Export CSV + Reset */}
      <span className="ml-auto flex shrink-0 items-center gap-1.5">
        <Popover
          open={viewsOpen}
          onClose={() => setViewsOpen(false)}
          width={310}
          align="right"
          anchor={
            <Button
              size="sm"
              active={viewsOpen}
              onClick={() => setViewsOpen((v) => !v)}
              title="One-click filter presets and your saved views"
              className="h-[26px] gap-1.5 px-2 text-xs"
            >
              <Icon.Sparkles size={12} {...ICON} className="text-accent" />
              <span className="font-medium">Views</span>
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
              <IconButton size="sm" label="Close" onClick={() => setViewsOpen(false)}>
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

            <div className="border-t border-line pt-2 space-y-1.5">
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
                  Save any combination of filters above to jump back to it in one click.
                </p>
              ) : (
                <div className="max-h-36 space-y-0.5 overflow-y-auto scroll-area">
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

        <Button
          size="sm"
          variant="ghost"
          onClick={() => {
            window.location.assign(exportHref);
          }}
          title="Download all accounts matching the current filters as CSV"
          className="h-[26px] gap-1 px-2 text-xs"
        >
          <Icon.Download size={12} {...ICON} />
          <span className="hidden sm:inline">CSV</span>
        </Button>

        {filterCount > 0 && (
          <Button
            size="sm"
            variant="ghost"
            onClick={onClearAll}
            title="Clear active filters while keeping your current tab and page size"
            className="h-[26px] gap-1 px-2 text-xs text-muted hover:text-ink"
          >
            <Icon.FunnelX size={12} {...ICON} />
            Reset
          </Button>
        )}
      </span>
    </>
  );
}

function DateRangeSection({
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
  onFrom: (v: string) => void;
  onTo: (v: string) => void;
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
