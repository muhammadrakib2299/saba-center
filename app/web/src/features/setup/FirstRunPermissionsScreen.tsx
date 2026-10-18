import { useState, useMemo, useEffect } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, type Session } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { BrandMark, Button, Callout, cx } from "../../components/ui";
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
      showToast("All 40 capabilities enabled.");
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
    if (window.confirm("Close TG Sell Automations?")) {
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
    <div className="min-h-screen bg-app text-ink flex flex-col font-sans select-none p-4 sm:p-6 lg:p-8">
      <div className="w-[min(1080px,100%)] mx-auto flex flex-col gap-5 flex-1">
        {/* Clean, Simple Top Header Area (No clunky top bar) */}
        <div className="flex items-center justify-between pb-1">
          <div className="flex items-center gap-3">
            <BrandMark size={32} />
            <div>
              <div className="font-bold text-base tracking-tight text-ink flex items-center gap-2">
                First-Run Permission Setup
                <span className="text-[10px] font-semibold uppercase tracking-wider bg-accent-blue/15 text-accent-blue border border-accent-blue/30 px-2 py-0.5 rounded-full">
                  Device Access
                </span>
              </div>
              <div className="text-xs text-muted">
                Configure application capabilities and system access on this machine
              </div>
            </div>
          </div>

          {/* Clean Desktop Window Controls */}
          <div className="flex items-center gap-1 bg-surface border border-line rounded-lg p-0.5 shadow-2xs">
            <button
              type="button"
              title="Minimize window"
              aria-label="Minimize"
              onClick={handleMinimize}
              className="w-7 h-7 flex items-center justify-center rounded hover:bg-sunken text-muted hover:text-ink transition-colors"
            >
              <Icon.Minus size={13} {...ICON} />
            </button>
            <button
              type="button"
              title="Maximize or restore"
              aria-label="Maximize"
              onClick={handleMaximize}
              className="w-7 h-7 flex items-center justify-center rounded hover:bg-sunken text-muted hover:text-ink transition-colors"
            >
              <Icon.Maximize size={12} {...ICON} />
            </button>
            <button
              type="button"
              title="Close window"
              aria-label="Close"
              onClick={handleClose}
              className="w-7 h-7 flex items-center justify-center rounded hover:bg-bad/80 hover:text-white text-muted transition-colors"
            >
              <Icon.X size={13} {...ICON} />
            </button>
          </div>
        </div>

        {/* Main Content Card (Clean & Professional) */}
        <main className="bg-surface border border-line rounded-2xl p-6 sm:p-8 shadow-sm flex flex-col gap-6">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-ink mb-1.5">
              Choose your permissions
            </h1>
            <p className="text-xs sm:text-sm text-muted max-w-2xl leading-relaxed">
              Before the login screen appears, review which capabilities Saba Desktop may use. You can enable
              permissions individually or choose <strong className="text-ink">“Allow all access”</strong> to select
              every capability for review.
            </p>
          </div>

          <Callout tone="info" className="text-xs">
            <span className="font-semibold block mb-0.5 text-accent-blue">You are in full control</span>
            These app-level capability permissions authorize automation workflows (Telegram portable clients, MTProto
            session streaming, process management, and browser automation). Sensitive operations still respect native
            Windows security constraints.
          </Callout>

          {/* Bulk "Allow all access" Card */}
          <section className="bg-gradient-to-r from-accent-blue/10 via-surface to-accent-blue/5 border border-accent-blue/30 rounded-xl p-5 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 shadow-xs">
            <div>
              <div className="flex items-center gap-2 mb-1">
                <h3 className="font-bold text-sm text-ink">Allow all access</h3>
                <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-accent-blue text-white shadow-xs">
                  Recommended for full workflows
                </span>
              </div>
              <p className="text-xs text-muted max-w-lg leading-relaxed">
                Select all 40 capabilities at once. Grants full device automations for MTProto sessions, process
                monitoring, and isolated portable instances.
              </p>
            </div>

            <div className="flex items-center gap-3 self-end sm:self-center">
              <span
                className={cx(
                  "text-xs font-bold px-2 py-1 rounded-md",
                  isAllSelected
                    ? "text-emerald-700 bg-emerald-100 dark:bg-emerald-950 dark:text-emerald-400"
                    : isNoneSelected
                    ? "text-muted bg-sunken"
                    : "text-amber-700 bg-amber-100 dark:bg-amber-950 dark:text-amber-400"
                )}
              >
                {isAllSelected ? "All Granted" : isNoneSelected ? "Off" : "Partial (Active)"}
              </span>

              {/* Styled Switch */}
              <label className="relative inline-flex items-center cursor-pointer">
                <input
                  type="checkbox"
                  className="sr-only peer"
                  checked={isAllSelected}
                  onChange={(e) => handleToggleAll(e.target.checked)}
                />
                <div className="w-12 h-6 bg-line peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[3px] after:bg-white after:border-line after:border after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:bg-accent-blue shadow-inner"></div>
              </label>
            </div>
          </section>

          {/* Clean Category Navigation Bar (No Search Bar) */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line pb-3">
            <div className="flex items-center gap-1.5 flex-wrap">
              <button
                type="button"
                onClick={() => setCategoryFilter("")}
                className={cx(
                  "px-3 py-1.5 rounded-lg text-xs font-medium transition-colors",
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
                    "px-3 py-1.5 rounded-lg text-xs font-medium transition-colors",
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
              className="px-3 py-1.5 text-xs font-medium text-muted hover:text-ink bg-sunken hover:bg-line/70 border border-line rounded-lg transition-colors"
            >
              {collapsedGroups.size > 0 ? "Expand all" : "Collapse all"}
            </button>
          </div>

          {/* Capability Groups Grid */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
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
                  <div className="bg-sunken/60 border-b border-line px-4 py-3 flex items-center justify-between">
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
                          <Icon.ChevronDown size={14} {...ICON} />
                        ) : (
                          <Icon.ChevronUp size={14} {...ICON} />
                        )}
                      </button>
                    </div>
                  </div>

                  {/* Group Items */}
                  {!isCollapsed && (
                    <div className="divide-y divide-line/60 px-3 py-1 flex-1">
                      {group.items.map((cap) => {
                        const isChecked = selected.has(cap.name);
                        return (
                          <label
                            key={cap.id}
                            className={cx(
                              "flex items-center justify-between gap-3 py-2.5 px-2 rounded-lg cursor-pointer transition-colors",
                              isChecked ? "hover:bg-accent-blue/5" : "hover:bg-sunken/50 opacity-80"
                            )}
                          >
                            <div className="flex items-center gap-2.5 min-w-0">
                              <span className="w-7 h-7 rounded-lg bg-accent-blue/10 text-accent-blue flex items-center justify-center font-mono text-xs font-bold flex-shrink-0 border border-accent-blue/20">
                                {cap.icon}
                              </span>
                              <div className="min-w-0">
                                <div className="text-xs font-semibold text-ink flex items-center gap-1.5 flex-wrap">
                                  <span>{cap.name}</span>
                                  {cap.sensitive && (
                                    <span className="text-[9px] px-1.5 py-0.2 rounded font-medium bg-amber-500/15 text-amber-700 dark:text-amber-400 border border-amber-500/30">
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
            <div className="bg-sunken/60 border border-accent-blue/40 rounded-xl p-5 flex flex-col gap-4 animate-in fade-in duration-200">
              <div className="flex items-center justify-between border-b border-line pb-3">
                <h3 className="font-bold text-sm text-ink flex items-center gap-2">
                  <Icon.ShieldCheck size={16} {...ICON} className="text-accent-blue" />
                  Permission Review & Confirmation
                </h3>
                <span className="text-xs font-semibold bg-accent-blue text-white px-2.5 py-0.5 rounded-full">
                  Confirmation Step
                </span>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs">
                <div className="bg-surface border border-line rounded-lg p-3 flex justify-between items-center">
                  <span className="text-muted">Total Capabilities Selected:</span>
                  <b className="font-mono text-ink text-sm">
                    {selectedCount} / {allCount}
                  </b>
                </div>

                <div className="bg-surface border border-line rounded-lg p-3 flex justify-between items-center">
                  <span className="text-muted">High-Impact Capabilities:</span>
                  <b className="font-mono text-amber-600 dark:text-amber-400 text-sm">{sensitiveCount}</b>
                </div>
              </div>

              {sensitiveCount > 0 && (
                <div className="bg-amber-500/10 border border-amber-500/30 text-amber-800 dark:text-amber-300 rounded-lg p-3.5 text-xs leading-relaxed flex items-start gap-2.5">
                  <Icon.Alert size={16} {...ICON} className="flex-shrink-0 mt-0.5 text-amber-600" />
                  <div>
                    <strong className="block font-semibold mb-0.5">High-Impact Capabilities Selected</strong>
                    You have enabled sensitive access including Administrator operations, Command execution, Process
                    control, and Registry access. These allow the desktop app to manage portable processes and automated
                    sessions cleanly without interruptions.
                  </div>
                </div>
              )}

              {/* Category Breakdown Badges */}
              <div className="flex flex-wrap gap-2 pt-1">
                {CAPABILITY_GROUPS.map((g) => {
                  const cnt = g.items.filter((item) => selected.has(item.name)).length;
                  return (
                    <span
                      key={g.name}
                      className={cx(
                        "text-[11px] px-2.5 py-1 rounded-lg border font-medium",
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

          {/* Bottom Action Footer */}
          <div className="border-t border-line pt-5 flex flex-col sm:flex-row items-center justify-between gap-4 mt-2">
            <div>
              <div className="text-xs font-semibold text-ink flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-full bg-emerald-500"></span>
                <span>
                  {selectedCount} of {allCount} capabilities selected
                </span>
              </div>
              <div className="text-[11px] text-muted">You can adjust or inspect these choices on the Account page.</div>
            </div>

            <div className="flex items-center gap-3 w-full sm:w-auto">
              <Button
                variant="default"
                size="sm"
                onClick={() => {
                  setSelected(new Set());
                  showToast("Cleared all choices.");
                }}
                disabled={saveMutation.isPending}
              >
                Reset choices
              </Button>

              {currentStep === 1 ? (
                <Button
                  variant="primary"
                  size="sm"
                  onClick={() => setCurrentStep(2)}
                  className="flex items-center gap-1.5"
                >
                  Review permissions →
                </Button>
              ) : (
                <Button
                  variant="primary"
                  size="sm"
                  onClick={() => saveMutation.mutate()}
                  disabled={saveMutation.isPending}
                  className="flex items-center gap-1.5 bg-accent-blue hover:bg-accent-blue/90"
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
          </div>
        </main>
      </div>

      {/* Toast popup */}
      {toastMessage && (
        <div className="fixed bottom-6 right-6 bg-[#111f36] text-white px-4 py-2.5 rounded-xl shadow-lg border border-white/10 text-xs z-50 flex items-center gap-2 animate-in fade-in slide-in-from-bottom-2">
          <Icon.Check size={14} {...ICON} className="text-emerald-400" />
          <span>{toastMessage}</span>
        </div>
      )}
    </div>
  );
}
