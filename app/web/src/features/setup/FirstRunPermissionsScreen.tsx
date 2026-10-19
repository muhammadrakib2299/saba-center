import { useState, useMemo, useEffect } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, type Session } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { BrandMark, Button, cx } from "../../components/ui";
import {
  CAPABILITY_GROUPS,
  ALL_CAPABILITIES,
  SENSITIVE_CAPABILITIES,
  DEFAULT_SELECTED_PERMISSIONS,
} from "./permissionsData";

export interface FirstRunPermissionsScreenProps {
  session?: Session;
  onComplete: () => void;
}

export function FirstRunPermissionsScreen({ onComplete }: FirstRunPermissionsScreenProps) {
  const queryClient = useQueryClient();

  // Query device permissions & real device info from server
  const permissionsQuery = useQuery({
    queryKey: ["device-permissions"],
    queryFn: api.getDevicePermissions,
    staleTime: 60_000,
  });

  // Selected permission set: default to ALL permissions so user has full capabilities
  const [selected, setSelected] = useState<Set<string>>(() => new Set(DEFAULT_SELECTED_PERMISSIONS));
  const [currentStep, setCurrentStep] = useState<1 | 2>(1);
  const [categoryFilter, setCategoryFilter] = useState("");
  const [collapsedGroups, setCollapsedGroups] = useState<Set<string>>(new Set());
  const [toastMessage, setToastMessage] = useState<string | null>(null);

  // If already saved on server, sync into local state if needed
  useEffect(() => {
    if (permissionsQuery.data?.granted_permissions?.length) {
      setSelected(new Set(permissionsQuery.data.granted_permissions));
    }
  }, [permissionsQuery.data]);

  const showToast = (msg: string) => {
    setToastMessage(msg);
    setTimeout(() => {
      setToastMessage((cur) => (cur === msg ? null : cur));
    }, 2800);
  };

  const allCount = ALL_CAPABILITIES.length;
  const selectedCount = selected.size;
  const isAllSelected = selectedCount === allCount;
  const isNoneSelected = selectedCount === 0;

  const sensitiveCount = useMemo(() => {
    let count = 0;
    selected.forEach((name) => {
      if (SENSITIVE_CAPABILITIES.has(name)) count++;
    });
    return count;
  }, [selected]);

  // Bulk toggle
  const handleToggleAll = (enabled: boolean) => {
    if (enabled) {
      setSelected(new Set(ALL_CAPABILITIES.map((c) => c.name)));
      showToast(`All ${allCount} capabilities enabled.`);
    } else {
      setSelected(new Set());
      showToast("All capabilities cleared.");
    }
  };

  const handleToggleGroup = (groupName: string, enableAll: boolean) => {
    const group = CAPABILITY_GROUPS.find((g) => g.name === groupName);
    if (!group) return;
    const next = new Set(selected);
    group.items.forEach((c) => {
      if (enableAll) next.add(c.name);
      else next.delete(c.name);
    });
    setSelected(next);
  };

  const handleToggleItem = (capabilityName: string) => {
    const next = new Set(selected);
    if (next.has(capabilityName)) next.delete(capabilityName);
    else next.add(capabilityName);
    setSelected(next);
  };

  const toggleGroupCollapse = (groupName: string) => {
    const next = new Set(collapsedGroups);
    if (next.has(groupName)) next.delete(groupName);
    else next.add(groupName);
    setCollapsedGroups(next);
  };

  const toggleExpandAll = () => {
    if (collapsedGroups.size > 0) {
      setCollapsedGroups(new Set());
    } else {
      setCollapsedGroups(new Set(CAPABILITY_GROUPS.map((g) => g.name)));
    }
  };

  // Mutation to persist granted permissions to backend
  const saveMutation = useMutation({
    mutationFn: async () => {
      const permsArray = Array.from(selected);
      return await api.saveDevicePermissions(permsArray, isAllSelected);
    },
    onSuccess: (data) => {
      localStorage.setItem("tgsell_device_permissions_completed", "true");
      queryClient.setQueryData(["device-permissions"], data);
      showToast("Device permissions saved successfully!");
      setTimeout(() => {
        onComplete();
      }, 400);
    },
    onError: (err) => {
      showToast(`Error saving permissions: ${err instanceof Error ? err.message : String(err)}`);
    },
  });

  // Window control helpers
  const handleMinimize = () => {
    api.systemWindowMinimize().catch(() => {});
  };
  const handleMaximize = () => {
    api.systemWindowMaximize().catch(() => {});
  };
  const handleClose = () => {
    // `/system/window/close` stops the whole project now, server included — say so.
    if (window.confirm("Stop TG Sell Automations? This closes the window and stops the server.")) {
      api.systemWindowClose().catch(() => window.close());
    }
  };

  // Filtered capability groups
  const filteredGroups = useMemo(() => {
    return CAPABILITY_GROUPS.filter((group) => {
      if (!categoryFilter) return true;
      return group.name === categoryFilter;
    });
  }, [categoryFilter]);

  return (
    <div className="h-screen max-h-screen w-screen bg-app text-ink flex flex-col font-sans select-none overflow-hidden">
      {/* Pinned Top Bar (Compact, Clean Header with Window Controls) */}
      <header className="shrink-0 h-12 bg-surface border-b border-line px-5 flex items-center justify-between z-20 shadow-2xs">
        <div className="flex items-center gap-2.5">
          <BrandMark size={24} />
          <div className="flex items-center gap-2">
            <span className="font-bold text-xs sm:text-sm text-ink tracking-tight">
              First-Run Permission Setup
            </span>
            <span className="text-[10px] font-semibold uppercase tracking-wider bg-accent-blue/15 text-accent-blue border border-accent-blue/30 px-2 py-0.5 rounded-full">
              Device Access
            </span>
          </div>
        </div>

        {/* Clean Desktop Window Controls */}
        <div className="flex items-center gap-1 bg-sunken/60 border border-line rounded-lg p-0.5 shadow-2xs">
          <button
            type="button"
            title="Minimize window"
            aria-label="Minimize"
            onClick={handleMinimize}
            className="w-6 h-6 flex items-center justify-center rounded hover:bg-surface text-muted hover:text-ink transition-colors"
          >
            <Icon.Minus size={12} {...ICON} />
          </button>
          <button
            type="button"
            title="Maximize or restore"
            aria-label="Maximize"
            onClick={handleMaximize}
            className="w-6 h-6 flex items-center justify-center rounded hover:bg-surface text-muted hover:text-ink transition-colors"
          >
            <Icon.Maximize size={11} {...ICON} />
          </button>
          <button
            type="button"
            title="Close window"
            aria-label="Close"
            onClick={handleClose}
            className="w-6 h-6 flex items-center justify-center rounded hover:bg-bad/80 hover:text-white text-muted transition-colors"
          >
            <Icon.X size={12} {...ICON} />
          </button>
        </div>
      </header>

      {/* Scrollable Middle Content Area with Custom Scrollbar */}
      <div className="flex-1 min-h-0 overflow-y-auto scroll-area px-4 sm:px-6 py-4">
        <div className="w-[min(1080px,100%)] mx-auto flex flex-col gap-4">
          {/* Compact "Allow all access" Toggle Bar (Small width and height) */}
          <section className="bg-surface border border-accent-blue/30 rounded-xl px-4 py-2 flex items-center justify-between gap-3 shadow-2xs">
            <div className="flex items-center gap-2.5 min-w-0">
              <span className="w-6 h-6 rounded-md bg-accent-blue/10 text-accent-blue flex items-center justify-center font-bold text-xs flex-shrink-0">
                ✓
              </span>
              <div className="min-w-0 flex items-center gap-2">
                <span className="font-bold text-xs text-ink">Allow all access</span>
                <span className="text-[10px] text-muted">
                  (Grant all {allCount} capabilities across all categories)
                </span>
              </div>
            </div>

            <div className="flex items-center gap-2.5 flex-shrink-0">
              <span
                className={cx(
                  "text-[10px] font-bold px-2 py-0.5 rounded",
                  isAllSelected
                    ? "text-emerald-700 bg-emerald-100 dark:bg-emerald-950 dark:text-emerald-400"
                    : isNoneSelected
                    ? "text-muted bg-sunken"
                    : "text-amber-700 bg-amber-100 dark:bg-amber-950 dark:text-amber-400"
                )}
              >
                {isAllSelected ? "All Granted" : isNoneSelected ? "Off" : "Partial"}
              </span>

              {/* Styled Switch */}
              <label className="relative inline-flex items-center cursor-pointer">
                <input
                  type="checkbox"
                  className="sr-only peer"
                  checked={isAllSelected}
                  onChange={(e) => handleToggleAll(e.target.checked)}
                />
                <div className="w-10 h-5 bg-line peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-line after:border after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-accent-blue shadow-inner"></div>
              </label>
            </div>
          </section>

          {/* Clean Category Navigation Bar */}
          <div className="flex flex-wrap items-center justify-between gap-2 bg-surface/60 border border-line rounded-xl px-3 py-2">
            <div className="flex items-center gap-1.5 flex-wrap">
              <button
                type="button"
                onClick={() => setCategoryFilter("")}
                className={cx(
                  "px-2.5 py-1 rounded-lg text-xs font-medium transition-colors",
                  !categoryFilter
                    ? "bg-accent-blue text-white shadow-2xs"
                    : "bg-sunken text-muted hover:text-ink hover:bg-line/50"
                )}
              >
                All categories ({CAPABILITY_GROUPS.length})
              </button>
              {CAPABILITY_GROUPS.map((g) => (
                <button
                  key={g.name}
                  type="button"
                  onClick={() => setCategoryFilter(categoryFilter === g.name ? "" : g.name)}
                  className={cx(
                    "px-2.5 py-1 rounded-lg text-xs font-medium transition-colors",
                    categoryFilter === g.name
                      ? "bg-accent-blue text-white shadow-2xs"
                      : "bg-sunken text-muted hover:text-ink hover:bg-line/50"
                  )}
                >
                  {g.name}
                </button>
              ))}
            </div>

            <button
              type="button"
              onClick={toggleExpandAll}
              className="px-2.5 py-1 text-xs font-medium text-muted hover:text-ink bg-sunken hover:bg-line/70 border border-line rounded-lg transition-colors"
            >
              {collapsedGroups.size > 0 ? "Expand all" : "Collapse all"}
            </button>
          </div>

          {/* Capability Groups Grid */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3.5">
            {filteredGroups.map((group) => {
              const isCollapsed = collapsedGroups.has(group.name);
              const groupEnabledCount = group.items.filter((item) => selected.has(item.name)).length;
              const isGroupAllEnabled = groupEnabledCount === group.items.length;

              return (
                <div
                  key={group.name}
                  className="bg-surface border border-line rounded-xl overflow-hidden shadow-2xs flex flex-col"
                >
                  {/* Group Header */}
                  <div className="bg-sunken/60 border-b border-line px-3.5 py-2.5 flex items-center justify-between">
                    <div>
                      <div className="font-bold text-xs text-ink flex items-center gap-2">
                        {group.name}
                        <span className="text-[10px] font-medium text-muted bg-surface border border-line px-1.5 py-0.5 rounded-md">
                          {groupEnabledCount} of {group.items.length} enabled
                        </span>
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => handleToggleGroup(group.name, !isGroupAllEnabled)}
                        className="text-[10px] font-semibold text-accent-blue hover:underline"
                      >
                        {isGroupAllEnabled ? "Deselect group" : "Select all"}
                      </button>
                      <button
                        type="button"
                        onClick={() => toggleGroupCollapse(group.name)}
                        className="p-1 text-muted hover:text-ink rounded transition-colors"
                        title={isCollapsed ? "Expand group" : "Collapse group"}
                      >
                        {isCollapsed ? (
                          <Icon.ChevronDown size={13} {...ICON} />
                        ) : (
                          <Icon.ChevronUp size={13} {...ICON} />
                        )}
                      </button>
                    </div>
                  </div>

                  {/* Group Items */}
                  {!isCollapsed && (
                    <div className="divide-y divide-line/60 px-3 py-0.5 flex-1">
                      {group.items.map((cap) => {
                        const isChecked = selected.has(cap.name);
                        return (
                          <label
                            key={cap.id}
                            className={cx(
                              "flex items-center justify-between gap-3 py-2 px-1.5 rounded-lg cursor-pointer transition-colors",
                              isChecked ? "hover:bg-accent-blue/5" : "hover:bg-sunken/50 opacity-80"
                            )}
                          >
                            <div className="flex items-center gap-2.5 min-w-0">
                              <span className="w-6 h-6 rounded-md bg-accent-blue/10 text-accent-blue flex items-center justify-center font-mono text-xs font-bold flex-shrink-0 border border-accent-blue/20">
                                {cap.icon}
                              </span>
                              <div className="min-w-0">
                                <div className="text-xs font-semibold text-ink flex items-center gap-1.5 flex-wrap leading-tight">
                                  <span>{cap.name}</span>
                                  {cap.sensitive && (
                                    <span className="text-[9px] px-1 py-0.2 rounded font-medium bg-amber-500/15 text-amber-700 dark:text-amber-400 border border-amber-500/30">
                                      High Impact
                                    </span>
                                  )}
                                </div>
                                <div className="text-[11px] text-muted truncate">{cap.desc}</div>
                              </div>
                            </div>

                            <input
                              type="checkbox"
                              checked={isChecked}
                              onChange={() => handleToggleItem(cap.name)}
                              className="w-4 h-4 rounded text-accent-blue focus:ring-accent-blue border-line cursor-pointer flex-shrink-0"
                            />
                          </label>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          {/* Step 2 Review & Confirmation Drawer */}
          {currentStep === 2 && (
            <div className="bg-sunken/60 border border-accent-blue/40 rounded-xl p-4 flex flex-col gap-3 animate-in fade-in duration-200">
              <div className="flex items-center justify-between border-b border-line pb-2.5">
                <h3 className="font-bold text-xs text-ink flex items-center gap-2">
                  <Icon.ShieldCheck size={14} {...ICON} className="text-accent-blue" />
                  Permission Review & Confirmation
                </h3>
                <span className="text-[10px] font-semibold bg-accent-blue text-white px-2 py-0.5 rounded-full">
                  Confirmation Step
                </span>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                <div className="bg-surface border border-line rounded-lg p-2.5 flex justify-between items-center">
                  <span className="text-muted">Total Capabilities Selected:</span>
                  <b className="font-mono text-ink text-xs">
                    {selectedCount} / {allCount}
                  </b>
                </div>

                <div className="bg-surface border border-line rounded-lg p-2.5 flex justify-between items-center">
                  <span className="text-muted">High-Impact Capabilities:</span>
                  <b className="font-mono text-amber-600 dark:text-amber-400 text-xs">{sensitiveCount}</b>
                </div>
              </div>

              {sensitiveCount > 0 && (
                <div className="bg-amber-500/10 border border-amber-500/30 text-amber-800 dark:text-amber-300 rounded-lg p-2.5 text-xs leading-relaxed flex items-start gap-2">
                  <Icon.Alert size={14} {...ICON} className="flex-shrink-0 mt-0.5 text-amber-600" />
                  <div>
                    <strong className="block font-semibold mb-0.5">High-Impact Capabilities Selected</strong>
                    Sensitive capabilities (Administrator, Command execution, Process control, Registry) allow the
                    desktop app to manage portable processes and automated sessions cleanly without interruptions.
                  </div>
                </div>
              )}

              {/* Category Breakdown Badges */}
              <div className="flex flex-wrap gap-1.5 pt-0.5">
                {CAPABILITY_GROUPS.map((g) => {
                  const cnt = g.items.filter((item) => selected.has(item.name)).length;
                  return (
                    <span
                      key={g.name}
                      className={cx(
                        "text-[10px] px-2 py-0.5 rounded-md border font-medium",
                        cnt > 0
                          ? "bg-surface border-line text-ink"
                          : "bg-sunken border-line/50 text-muted opacity-60"
                      )}
                    >
                      {g.name}: <b className="font-mono">{cnt}</b>/{g.items.length}
                    </span>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Pinned Bottom Action Footer (Always visible, Never cut off) */}
      <footer className="shrink-0 bg-surface border-t border-line px-5 sm:px-8 py-3 flex items-center justify-between z-20 shadow-md">
        <div className="flex items-center gap-2">
          <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse"></span>
          <span className="text-xs font-semibold text-ink">
            {selectedCount} of {allCount} capabilities selected
          </span>
        </div>

        <div className="flex items-center gap-2.5">
          <Button
            variant="default"
            size="sm"
            onClick={() => {
              setSelected(new Set());
              showToast("Cleared all choices.");
            }}
            disabled={saveMutation.isPending}
          >
            Reset
          </Button>

          {currentStep === 1 ? (
            <Button
              variant="primary"
              size="sm"
              onClick={() => setCurrentStep(2)}
              className="flex items-center gap-1.5 text-xs"
            >
              Review permissions →
            </Button>
          ) : (
            <Button
              variant="primary"
              size="sm"
              onClick={() => saveMutation.mutate()}
              disabled={saveMutation.isPending}
              className="flex items-center gap-1.5 bg-accent-blue hover:bg-accent-blue/90 text-xs"
            >
              {saveMutation.isPending ? (
                <>
                  <Icon.Spinner size={12} {...ICON} className="animate-spin" />
                  Saving choices...
                </>
              ) : (
                <>Confirm & continue to login →</>
              )}
            </Button>
          )}
        </div>
      </footer>

      {/* Toast popup */}
      {toastMessage && (
        <div className="fixed bottom-14 right-6 bg-[#111f36] text-white px-3.5 py-2 rounded-xl shadow-lg border border-white/10 text-xs z-50 flex items-center gap-2 animate-in fade-in slide-in-from-bottom-2">
          <Icon.Check size={13} {...ICON} className="text-emerald-400" />
          <span>{toastMessage}</span>
        </div>
      )}
    </div>
  );
}
