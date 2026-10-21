import { useState, useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import {
  Pill,
  RelativeTime,
  SkeletonText,
  cx,
} from "../../components/ui";
import {
  CAPABILITY_GROUPS,
  ALL_CAPABILITIES,
} from "../setup/permissionsData";

export function DevicePermissionsTab() {
  const permsQuery = useQuery({
    queryKey: ["device-permissions"],
    queryFn: api.getDevicePermissions,
    refetchInterval: 60_000,
  });

  const [search, setSearch] = useState("");
  const [selectedCategory, setSelectedCategory] = useState<string>("all");
  const [filterType, setFilterType] = useState<"all" | "granted" | "sensitive">("all");
  const [elevating, setElevating] = useState(false);
  const [elevateMsg, setElevateMsg] = useState<string | null>(null);

  async function onElevate() {
    setElevating(true);
    setElevateMsg(null);
    try {
      const res = await api.elevateDevicePermissions();
      if (res.already_admin) {
        setElevateMsg("Already running as Administrator.");
        setElevating(false);
      } else if (res.launched) {
        // The elevated instance is starting; this one is shutting down to hand over the port.
        setElevateMsg("Accepted. Restarting as Administrator — this window will reload shortly…");
      } else {
        setElevateMsg(
          res.cancelled
            ? "The Administrator prompt was dismissed. Nothing changed."
            : "Could not start the elevated process.",
        );
        setElevating(false);
      }
    } catch (e) {
      setElevateMsg(e instanceof Error ? e.message : "Could not restart as Administrator.");
      setElevating(false);
    }
  }

  const data = permsQuery.data;
  const grantedSet = useMemo(() => new Set(data?.granted_permissions ?? []), [data]);
  const deviceInfo = data?.device_info;

  // Filtered capabilities
  const filteredGroups = useMemo(() => {
    const q = search.trim().toLowerCase();
    return CAPABILITY_GROUPS.map((group) => {
      if (selectedCategory !== "all" && group.name !== selectedCategory) return null;

      const matchingItems = group.items.filter((item) => {
        const matchesQuery =
          !q ||
          item.name.toLowerCase().includes(q) ||
          item.desc.toLowerCase().includes(q) ||
          item.category.toLowerCase().includes(q);

        if (!matchesQuery) return false;

        const isGranted = grantedSet.has(item.name);
        if (filterType === "granted" && !isGranted) return false;
        if (filterType === "sensitive" && !item.sensitive) return false;

        return true;
      });

      if (matchingItems.length === 0) return null;
      return {
        ...group,
        items: matchingItems,
      };
    }).filter(Boolean) as typeof CAPABILITY_GROUPS;
  }, [search, selectedCategory, filterType, grantedSet]);

  if (permsQuery.isLoading) {
    return (
      <div className="p-4 space-y-4">
        <SkeletonText lines={6} />
      </div>
    );
  }

  const totalGranted = data?.granted_count ?? grantedSet.size;
  const sensitiveGranted = data?.sensitive_count ?? 0;
  const allCount = ALL_CAPABILITIES.length;
  const sensitiveTotal = ALL_CAPABILITIES.filter((c) => c.sensitive).length;
  // The real per-capability state from the backend: is a granted capability actually backed by
  // this device right now (admin in effect, network up, …)?
  const availability = data?.availability ?? {};
  const inEffect = data?.in_effect_count ?? 0;

  return (
    <div className="flex flex-col gap-4">
      {/* Top Header Card */}
      <div className="bg-surface border border-line rounded-2xl p-5 shadow-xs flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-2 mb-1">
            <h2 className="text-xl font-bold tracking-tight text-ink flex items-center gap-2">
              <Icon.ShieldCheck size={18} {...ICON} className="text-good" />
              Device Access & System Permissions
            </h2>
            <Pill value="Real System Capabilities · Read-Only" kind="plain" tone="good" dot />
            {data?.all_access && (
              <span className="text-[10px] font-semibold bg-accent-blue/15 text-accent-blue border border-accent-blue/30 px-2 py-0.5 rounded-full">
                All {allCount} Approved
              </span>
            )}
          </div>
          <p className="text-xs text-muted max-w-2xl leading-relaxed">
            These application permissions represent the real capabilities granted to Saba Desktop on this machine
            during First-Run setup. Displayed in strictly read-only mode to preserve device security and operational
            integrity.
          </p>
        </div>

        {data?.completed_at && (
          <div className="text-xs text-muted text-left md:text-right flex-shrink-0 bg-sunken/60 border border-line px-3.5 py-2 rounded-xl">
            <div className="text-[11px] text-faint">Approved on first-run</div>
            <div className="font-mono text-ink font-semibold">
              <RelativeTime value={data.completed_at} />
            </div>
          </div>
        )}
      </div>

      {/* Real Hardware & OS Information Widget */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="bg-surface border border-line rounded-xl p-3.5 flex flex-col justify-between">
          <div className="flex items-center justify-between text-muted text-xs mb-1">
            <span>Machine Hostname</span>
            <Icon.Desktop size={13} {...ICON} className="text-accent-blue" />
          </div>
          <div className="font-mono text-ink font-bold text-sm truncate" title={deviceInfo?.machine}>
            {deviceInfo?.machine || "—"}
          </div>
          <div className="text-[11px] text-muted mt-1 truncate">User: {deviceInfo?.username || "—"}</div>
        </div>

        <div className="bg-surface border border-line rounded-xl p-3.5 flex flex-col justify-between">
          <div className="flex items-center justify-between text-muted text-xs mb-1">
            <span>Operating System</span>
            <Icon.Desktop size={13} {...ICON} className="text-accent-blue" />
          </div>
          <div className="font-mono text-ink font-bold text-sm truncate" title={deviceInfo?.os_version}>
            {deviceInfo?.os || "Windows"}
          </div>
          <div className="text-[11px] text-muted mt-1 truncate">
            {deviceInfo?.architecture} · {deviceInfo?.screen_resolution}
          </div>
        </div>

        <div className="bg-surface border border-line rounded-xl p-3.5 flex flex-col justify-between">
          <div className="flex items-center justify-between text-muted text-xs mb-1">
            <span>Total Granted Access</span>
            <Icon.Check size={13} {...ICON} className="text-good" />
          </div>
          <div className="font-mono text-good font-bold text-lg">
            {totalGranted} <span className="text-xs font-normal text-muted">/ {allCount} capabilities</span>
          </div>
          <div className="text-[11px] text-muted mt-1">
            <span className="text-good font-semibold">{inEffect}</span> actually in effect on this device
          </div>
        </div>

        <div className="bg-surface border border-line rounded-xl p-3.5 flex flex-col justify-between">
          <div className="flex items-center justify-between text-muted text-xs mb-1">
            <span>High-Impact Access</span>
            <Icon.Alert size={13} {...ICON} className="text-amber-500" />
          </div>
          <div className="font-mono text-amber-600 dark:text-amber-400 font-bold text-lg">
            {sensitiveGranted} <span className="text-xs font-normal text-muted">/ {sensitiveTotal} sensitive</span>
          </div>
          <div className="text-[11px] text-muted mt-1">
            {deviceInfo?.is_admin ? "Elevated Administrator" : "Protected Standard Process"}
          </div>
        </div>
      </div>

      {/* Restart as Administrator — only shown when it would actually change something: Windows,
          not already elevated, and at least one granted capability is waiting on admin rights. */}
      {data?.can_elevate && (data?.needs_elevation?.length ?? 0) > 0 && (
        <div className="bg-amber-50 dark:bg-amber-500/10 border border-amber-300 dark:border-amber-500/30 rounded-xl p-3.5 flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-[240px] flex-1">
            <div className="flex items-center gap-2 text-amber-700 dark:text-amber-300 font-semibold text-sm">
              <Icon.Alert size={15} {...ICON} />
              {data.needs_elevation!.length} capabilit{data.needs_elevation!.length === 1 ? "y needs" : "ies need"} Administrator rights
            </div>
            <div className="text-[12px] text-muted mt-1">
              Granted, but not in effect while the app runs as a standard user:{" "}
              <span className="font-medium">{data.needs_elevation!.join(", ")}</span>. start.bat asks
              Windows for Administrator when it starts; this start went without it. Restarting as
              Administrator asks again — you confirm the Windows prompt.
            </div>
            {elevateMsg && (
              <div className="text-[12px] mt-1.5 text-amber-700 dark:text-amber-300">{elevateMsg}</div>
            )}
          </div>
          <button
            type="button"
            onClick={onElevate}
            disabled={elevating}
            className={cx(
              "shrink-0 rounded-lg px-3.5 py-2 text-sm font-semibold border transition-colors",
              elevating
                ? "bg-amber-200/50 text-muted border-amber-300 cursor-not-allowed"
                : "bg-amber-500 text-white border-amber-600 hover:bg-amber-600",
            )}
          >
            {elevating ? "Restarting…" : "Restart as Administrator"}
          </button>
        </div>
      )}

      {/* Toolbar: Search & Category Filter */}
      <div className="bg-surface border border-line rounded-xl p-3 flex flex-wrap items-center justify-between gap-3">
        <div className="relative flex-1 min-w-[220px]">
          <span className="absolute left-3 top-1/2 -translate-y-1/2 text-muted">
            <Icon.Search size={13} {...ICON} />
          </span>
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search granted capabilities (e.g. Administrator, Clipboard, Portables)..."
            className="w-full bg-sunken border border-line rounded-lg pl-8 pr-7 py-1.5 text-xs text-ink placeholder:text-muted focus:outline-none focus:border-accent-blue"
          />
          {search && (
            <button
              type="button"
              onClick={() => setSearch("")}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 text-muted hover:text-ink text-xs"
            >
              ✕
            </button>
          )}
        </div>

        {/* Category selector */}
        <div className="flex items-center gap-1.5 flex-wrap">
          <button
            type="button"
            onClick={() => setSelectedCategory("all")}
            className={cx(
              "px-2.5 py-1 rounded-lg text-xs font-medium transition-colors",
              selectedCategory === "all"
                ? "bg-accent-blue text-white shadow-2xs"
                : "bg-sunken text-muted hover:text-ink hover:bg-line/50"
            )}
          >
            All Categories
          </button>
          {CAPABILITY_GROUPS.map((g) => (
            <button
              key={g.name}
              type="button"
              onClick={() => setSelectedCategory(g.name)}
              className={cx(
                "px-2.5 py-1 rounded-lg text-xs font-medium transition-colors",
                selectedCategory === g.name
                  ? "bg-accent-blue text-white shadow-2xs"
                  : "bg-sunken text-muted hover:text-ink hover:bg-line/50"
              )}
            >
              {g.name}
            </button>
          ))}
        </div>

        {/* Filter tags */}
        <div className="flex items-center gap-1 border-l border-line pl-3">
          <button
            type="button"
            onClick={() => setFilterType("all")}
            className={cx(
              "px-2 py-1 rounded text-[11px] font-medium",
              filterType === "all" ? "text-ink font-bold underline" : "text-muted hover:text-ink"
            )}
          >
            All ({allCount})
          </button>
          <button
            type="button"
            onClick={() => setFilterType("granted")}
            className={cx(
              "px-2 py-1 rounded text-[11px] font-medium",
              filterType === "granted" ? "text-good font-bold underline" : "text-muted hover:text-ink"
            )}
          >
            Granted ({totalGranted})
          </button>
          <button
            type="button"
            onClick={() => setFilterType("sensitive")}
            className={cx(
              "px-2 py-1 rounded text-[11px] font-medium",
              filterType === "sensitive" ? "text-amber-600 font-bold underline" : "text-muted hover:text-ink"
            )}
          >
            High Impact ({sensitiveGranted})
          </button>
        </div>
      </div>

      {/* Categorized Capability Widget Cards */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {filteredGroups.map((group) => {
          const grantedInGroup = group.items.filter((item) => grantedSet.has(item.name)).length;

          return (
            <div
              key={group.name}
              className="bg-surface border border-line rounded-xl overflow-hidden shadow-2xs flex flex-col"
            >
              {/* Group Header */}
              <div className="bg-sunken/60 border-b border-line px-4 py-3 flex items-center justify-between">
                <div className="font-bold text-xs text-ink flex items-center gap-2">
                  <span>{group.name}</span>
                  <span className="text-[10px] font-mono text-muted bg-surface border border-line px-1.5 py-0.5 rounded">
                    {grantedInGroup} of {group.items.length} active
                  </span>
                </div>

                <div className="flex items-center gap-1.5">
                  {grantedInGroup === group.items.length ? (
                    <Pill value="All Granted" kind="plain" tone="good" size="sm" dot />
                  ) : grantedInGroup > 0 ? (
                    <Pill value="Partial" kind="plain" tone="warn" size="sm" dot />
                  ) : (
                    <Pill value="None" kind="plain" tone="neutral" size="sm" />
                  )}
                </div>
              </div>

              {/* Items List */}
              <div className="divide-y divide-line/60 px-3 py-1 flex-1">
                {group.items.map((item) => {
                  const isGranted = grantedSet.has(item.name);

                  return (
                    <div
                      key={item.id}
                      className={cx(
                        "flex items-center justify-between gap-3 py-2.5 px-2 rounded-lg transition-colors",
                        isGranted ? "bg-transparent" : "opacity-60 bg-sunken/30"
                      )}
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        <span
                          className={cx(
                            "w-7 h-7 rounded-lg flex items-center justify-center font-mono text-xs font-bold flex-shrink-0 border",
                            isGranted
                              ? "bg-emerald-500/10 text-emerald-600 border-emerald-500/20"
                              : "bg-sunken text-muted border-line"
                          )}
                        >
                          {item.icon}
                        </span>

                        <div className="min-w-0">
                          <div className="text-xs font-semibold text-ink flex items-center gap-1.5 flex-wrap">
                            <span>{item.name}</span>
                            {item.sensitive && (
                              <span className="text-[9px] px-1.5 py-0.2 rounded font-medium bg-amber-500/15 text-amber-700 dark:text-amber-400 border border-amber-500/30">
                                High Impact
                              </span>
                            )}
                          </div>
                          <div className="text-[11px] text-muted truncate">{item.desc}</div>
                        </div>
                      </div>

                      {/* Real status: granted AND actually backed by this device, or not */}
                      <div className="flex items-center gap-2 flex-shrink-0">
                        {(() => {
                          const state = availability[item.name];
                          const detail = state?.detail ?? "";
                          if (!isGranted) {
                            return (
                              <span className="inline-flex items-center gap-1 text-[11px] font-medium text-muted bg-sunken border border-line px-2 py-0.5 rounded-md">
                                Disabled
                              </span>
                            );
                          }
                          if (state && !state.available) {
                            // Granted, but the OS will not back it right now — the honest state.
                            return (
                              <span
                                title={detail}
                                className="inline-flex items-center gap-1 text-[11px] font-semibold text-amber-600 dark:text-amber-400 bg-amber-500/10 border border-amber-500/30 px-2 py-0.5 rounded-md"
                              >
                                <Icon.Alert size={11} strokeWidth={2.5} />
                                Not in effect
                              </span>
                            );
                          }
                          return (
                            <span
                              title={detail}
                              className="inline-flex items-center gap-1 text-[11px] font-semibold text-good bg-good/10 border border-good/20 px-2 py-0.5 rounded-md"
                            >
                              <Icon.Check size={11} strokeWidth={2.5} />
                              In effect
                            </span>
                          );
                        })()}
                        <span title="Read-only permission" className="flex items-center">
                          <Icon.Lock size={11} {...ICON} className="text-faint" />
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
