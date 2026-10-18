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
  const [search, setSearch] = useState("");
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
      }, 500);
    },
    onError: (err) => {
      showToast(`Error saving permissions: ${err instanceof Error ? err.message : String(err)}`);
    },
  });

  const deviceInfo = permissionsQuery.data?.device_info;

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
    const q = search.trim().toLowerCase();
    return CAPABILITY_GROUPS.map((group) => {
      if (categoryFilter && group.name !== categoryFilter) return null;
      const matchingItems = group.items.filter((item) => {
        if (!q) return true;
        return (
          item.name.toLowerCase().includes(q) ||
          item.desc.toLowerCase().includes(q) ||
          item.category.toLowerCase().includes(q)
        );
      });
      if (matchingItems.length === 0) return null;
      return {
        ...group,
        items: matchingItems,
      };
    }).filter(Boolean) as typeof CAPABILITY_GROUPS;
  }, [search, categoryFilter]);

  return (
    <div className="min-h-screen bg-app text-ink flex flex-col font-sans select-none">
      {/* Top Bar Header */}
      <header className="h-[64px] bg-gradient-to-r from-[#111f36] to-[#1a3354] text-white flex items-center justify-between px-5 sm:px-8 border-b border-[#244169] shadow-sm select-none">
        <div className="flex items-center gap-3">
          <BrandMark size={36} />
          <div>
            <div className="font-bold text-base tracking-tight leading-tight flex items-center gap-2">
              Saba Desktop Setup
              <span className="text-[10px] font-semibold uppercase tracking-wider bg-accent-blue/20 text-accent-blue border border-accent-blue/40 px-2 py-0.5 rounded-full">
                First-Run
              </span>
            </div>
            <div className="text-xs text-white/70 font-normal">Secure first-run capability configuration</div>
          </div>
        </div>

        <div className="flex items-center gap-4">
          <div className="hidden sm:flex items-center gap-2 text-xs text-white/80 bg-white/10 px-3 py-1.5 rounded-full border border-white/15">
            <span>Setup wizard</span>
            <b className="text-white font-mono">01 / 03</b>
          </div>

          {/* Desktop Window Controls */}
          <div className="flex items-center gap-1 bg-white/5 border border-white/10 rounded-lg p-0.5">
            <button
              type="button"
              title="Minimize window"
              aria-label="Minimize"
              onClick={handleMinimize}
              className="w-7 h-7 flex items-center justify-center rounded hover:bg-white/15 text-white/80 hover:text-white transition-colors"
            >
              <Icon.Minus size={13} {...ICON} />
            </button>
            <button
              type="button"
              title="Maximize or restore"
              aria-label="Maximize"
              onClick={handleMaximize}
              className="w-7 h-7 flex items-center justify-center rounded hover:bg-white/15 text-white/80 hover:text-white transition-colors"
            >
              <Icon.Maximize size={12} {...ICON} />
            </button>
            <button
              type="button"
              title="Close window"
              aria-label="Close"
              onClick={handleClose}
              className="w-7 h-7 flex items-center justify-center rounded hover:bg-bad/80 text-white/80 hover:text-white transition-colors"
            >
              <Icon.X size={13} {...ICON} />
            </button>
          </div>
        </div>
      </header>

      {/* Main 2-Column Layout */}
      <div className="w-[min(1240px,calc(100%-32px))] mx-auto my-6 grid grid-cols-1 md:grid-cols-[270px_minmax(0,1fr)] gap-6 flex-1 items-start">
        {/* Left Setup Rail */}
        <aside className="bg-surface border border-line rounded-2xl p-5 shadow-sm flex flex-col gap-5 sticky top-6">
          <div>
            <h3 className="font-semibold text-sm text-ink mb-1">Before you sign in</h3>
            <p className="text-xs text-muted leading-relaxed">
              Configure and approve the system access permissions this desktop app can request on this machine.
            </p>
          </div>

          {/* Stepper */}
          <div className="flex flex-col gap-2">
            <button
              type="button"
              onClick={() => setCurrentStep(1)}
              className={cx(
                "flex items-start gap-3 p-3 rounded-xl text-left transition-all w-full",
                currentStep === 1
                  ? "bg-accent-blue/10 border border-accent-blue/30 text-accent-blue font-semibold shadow-xs"
                  : "text-muted hover:bg-sunken hover:text-ink border border-transparent"
              )}
            >
              <span
                className={cx(
                  "w-6 h-6 rounded-full flex items-center justify-center text-xs flex-shrink-0 font-bold",
                  currentStep === 1
                    ? "bg-accent-blue text-white shadow-sm"
                    : "border border-line bg-surface text-muted"
                )}
              >
                1
              </span>
              <div className="text-xs">
                <div className="font-semibold text-ink">Permissions</div>
                <div className="text-[11px] text-muted font-normal">Choose device capabilities</div>
              </div>
            </button>

            <button
              type="button"
              onClick={() => setCurrentStep(2)}
              className={cx(
                "flex items-start gap-3 p-3 rounded-xl text-left transition-all w-full",
                currentStep === 2
                  ? "bg-accent-blue/10 border border-accent-blue/30 text-accent-blue font-semibold shadow-xs"
                  : "text-muted hover:bg-sunken hover:text-ink border border-transparent"
              )}
            >
              <span
                className={cx(
                  "w-6 h-6 rounded-full flex items-center justify-center text-xs flex-shrink-0 font-bold",
                  currentStep === 2
                    ? "bg-accent-blue text-white shadow-sm"
                    : "border border-line bg-surface text-muted"
                )}
              >
                2
              </span>
              <div className="text-xs">
                <div className="font-semibold text-ink">Review & confirm</div>
                <div className="text-[11px] text-muted font-normal">Check sensitive access</div>
              </div>
            </button>

            <div className="flex items-start gap-3 p-3 rounded-xl text-left w-full opacity-60 cursor-not-allowed">
              <span className="w-6 h-6 rounded-full flex items-center justify-center text-xs flex-shrink-0 font-bold border border-line bg-surface text-muted">
                3
              </span>
              <div className="text-xs">
                <div className="font-medium text-ink">Login & Dashboard</div>
                <div className="text-[11px] text-muted">Continue to your account</div>
              </div>
            </div>
          </div>

          {/* Real Device Info Widget */}
          <div className="bg-sunken/70 border border-line rounded-xl p-3.5 flex flex-col gap-2 text-xs">
            <div className="flex items-center justify-between border-b border-line/60 pb-2">
              <span className="font-semibold text-ink flex items-center gap-1.5">
                <Icon.Devices size={13} {...ICON} className="text-accent-blue" />
                Detected Device
              </span>
              <span
                className={cx(
                  "text-[10px] px-2 py-0.5 rounded-full font-medium",
                  deviceInfo?.is_admin
                    ? "bg-emerald-500/15 text-emerald-600 border border-emerald-500/30"
                    : "bg-blue-500/10 text-accent-blue border border-blue-500/20"
                )}
              >
                {deviceInfo?.is_admin ? "Administrator" : "Standard"}
              </span>
            </div>

            <div className="space-y-1.5 text-[11px]">
              <div className="flex justify-between">
                <span className="text-muted">OS / Host</span>
                <span className="font-mono text-ink font-medium text-right truncate max-w-[140px]">
                  {deviceInfo?.os} ({deviceInfo?.architecture})
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted">Machine</span>
                <span className="font-mono text-ink font-medium text-right truncate max-w-[140px]">
                  {deviceInfo?.machine}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted">User Account</span>
                <span className="font-mono text-ink font-medium">{deviceInfo?.username}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted">Display</span>
                <span className="font-mono text-ink font-medium">{deviceInfo?.screen_resolution}</span>
              </div>
            </div>
          </div>

          {/* Privacy Note */}
          <div className="bg-sunken/40 border border-line rounded-xl p-3.5 text-[11px] text-muted leading-relaxed mt-auto">
            <div className="font-semibold text-ink flex items-center gap-1 mb-1">
              <Icon.Lock size={12} {...ICON} className="text-accent-blue" />
              Privacy & Security First
            </div>
            Grant the access needed for high-speed automations. You can review choices on your Account page at any time.
            Windows OS security safeguards remain active.
          </div>
        </aside>

        {/* Right Content Pane */}
        <main className="bg-surface border border-line rounded-2xl p-6 sm:p-8 shadow-sm flex flex-col gap-6">
          <div>
            <div className="text-[11px] font-bold text-accent-blue tracking-wider uppercase mb-1">
              First-run permission setup
            </div>
            <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-ink mb-2">
              Choose your permissions
            </h1>
            <p className="text-xs sm:text-sm text-muted max-w-2xl leading-relaxed">
              Before the login screen appears, configure which capabilities Saba Desktop may use. You can toggle
              individual permissions or select <strong className="text-ink">“Allow all access”</strong> to empower all
              desktop automations seamlessly.
            </p>
          </div>

          <Callout tone="info" className="text-xs">
            <span className="font-semibold block mb-0.5 text-accent-blue">You are in full control</span>
            These app-level capability permissions authorize automation workflows (Telegram portable clients, MTProto
            session streaming, process management, and browser automation). Sensitive operations still respect native
            Windows security constraints.
          </Callout>

          {/* Bulk "Allow all access" Card */}
          <section className="bg-gradient-to-r from-accent-blue/10 via-surface to-accent-blue/5 border border-accent-blue/30 rounded-2xl p-5 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 shadow-xs">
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

          {/* Toolbar: Search, Category Filter, and Expand/Collapse */}
          <div className="flex flex-wrap items-center gap-3">
            <div className="relative flex-1 min-w-[200px]">
              <span className="absolute left-3 top-1/2 -translate-y-1/2 text-muted">
                <Icon.Search size={14} {...ICON} />
              </span>
              <input
                type="search"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search capabilities (e.g. Administrator, Screen, Process)..."
                className="w-full bg-surface border border-line rounded-xl pl-9 pr-8 py-2 text-xs text-ink placeholder:text-muted focus:outline-none focus:border-accent-blue transition-colors"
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

            <select
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value)}
              className="bg-surface border border-line rounded-xl px-3 py-2 text-xs text-ink focus:outline-none focus:border-accent-blue"
            >
              <option value="">All Categories ({CAPABILITY_GROUPS.length})</option>
              {CAPABILITY_GROUPS.map((g) => (
                <option key={g.name} value={g.name}>
                  {g.name} ({g.items.length})
                </option>
              ))}
            </select>

            <button
              type="button"
              onClick={toggleExpandAll}
              className="px-3 py-2 text-xs font-medium text-muted hover:text-ink bg-sunken hover:bg-line/70 border border-line rounded-xl transition-colors"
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
                  Step 2 of 2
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
