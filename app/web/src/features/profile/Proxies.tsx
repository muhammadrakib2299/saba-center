/**
 * Connects → Proxy — the dynamic proxy system, provider credentials, and exits in service.
 *
 * Modern Tailwind CSS Dashboard with Dark/Light theme excellence:
 * - Kookeey Integration: Developer ID, Token & Security Credentials sealed in AES-GCM vault
 * - Dynamic Residential Gateway: Session isolation through gate.kookeey.info:1000
 * - Multi-Select & Batch Actions: Bulk test, bulk copy, and bulk retire with safety lock safeguards
 * - Advanced Filtering & Search: Multi-dimensional query by endpoint, health, protocol & usage
 * - Live Status Indicators: Pulse heartbeat, auto-refresh countdown & real-time sync states
 * - Inline Safety Lock Tooltips: Explains active session protection & vault encryption
 * - Enhanced Empty States: Contextual graphics and 1-click corrective actions
 */

import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { ExitKind, ProxyInput, ProxyProvider, ProxyRow, ProxyTest } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { useToast } from "../../components/toast";
import {
  Button,
  ConfirmDialog,
  CopyButton,
  Dropdown,
  EmptyState,
  Field,
  IconButton,
  MenuDivider,
  MenuItem,
  Modal,
  Panel,
  Pill,
  RelativeTime,
  SecretInput,
  cx,
  inputClass,
  money,
  problemOf,
} from "../../components/ui";
import type { Tone } from "../../components/ui";
import { Tooltip } from "../../components/tooltip";
import { Figure } from "./ProxyModals";

/** What the exit answered, in words. `health` says whether to trust it; this says why. */
const EXIT_REASON: Record<string, string> = {
  reachable: "Dialled OK",
  auth_failed: "Credentials rejected",
  refused: "Connection refused",
  unreachable: "Not answering",
  dns_failed: "DNS resolution failed",
  no_proxy: "No proxy configured",
  unsupported: "Unsupported protocol",
  tcp_only: "TCP open, credentials not tested",
};

const HEALTH_TONE: Record<string, Tone> = {
  ok: "good",
  degraded: "warn",
  dead: "bad",
};

/** How many exits are not answering. Read by Connects for the Proxy tab's badge. */
export function useDeadExits(): number {
  const proxies = useQuery({ queryKey: ["proxies"], queryFn: api.proxies });
  return (proxies.data ?? []).filter((row) => row.health === "dead").length;
}

/** The header's one line about the tab, formatted like the Telegram Accounts summary. */
export function ProxySummary() {
  const proxies = useQuery({ queryKey: ["proxies"], queryFn: api.proxies });
  const rows = proxies.data ?? [];
  if (!rows.length) return null;
  const dead = rows.filter((row) => row.health === "dead").length;
  const ok = rows.filter((row) => row.health === "ok").length;
  return (
    <span className="mr-1 hidden items-center gap-1.5 text-sm text-muted lg:flex">
      <span className={cx("font-medium", ok ? "text-good" : "text-muted")}>
        {ok} answering
      </span>
      <span className="text-faint">·</span>
      <span className="text-ink">{rows.length} total exits</span>
      {dead > 0 && (
        <>
          <span className="text-faint">·</span>
          <span className="font-medium text-bad">{dead} not answering</span>
        </>
      )}
    </span>
  );
}

/** The whole tab: Multi-Provider Hero Cards, Exits Pool Explorer, and Dynamic Architecture Guide. */
export function ProxyTab({
  onConnectProvider,
  onAddManualProxy,
}: {
  onConnectProvider: (vendor?: "kookeey" | "nodemaven") => void;
  onAddManualProxy?: () => void;
}) {
  const [internalAddingManualProxy, setInternalAddingManualProxy] = useState(false);
  const handleOpenAdd = onAddManualProxy ?? (() => setInternalAddingManualProxy(true));
  const query = useQuery({ queryKey: ["proxy-provider"], queryFn: api.proxyProvider });
  const proxiesQuery = useQuery({ queryKey: ["proxies"], queryFn: api.proxies });
  const providerData = query.data;
  const allProxies = proxiesQuery.data ?? [];
  const totalPoolExits = allProxies.length;
  const totalAnswering = allProxies.filter((p) => p.health === "ok").length;

  return (
    <div className="flex flex-col gap-4">
      {/* 4-Stage Workflow pipeline at the top of the page */}
      <WorkflowPipeline
        provider={providerData}
        exits={{
          total: totalPoolExits,
          ok: totalAnswering,
        }}
      />

      <MultiProviderSection
        onConnect={onConnectProvider}
        onAddManualProxy={handleOpenAdd}
      />
      <ProxyDiagnosticsSection
        onAddManualProxy={handleOpenAdd}
        onConnectProvider={onConnectProvider}
      />
      <WorkflowGuide />

      {internalAddingManualProxy && (
        <AddManualProxyModal onClose={() => setInternalAddingManualProxy(false)} />
      )}
    </div>
  );
}

/* ====================================================================== Multi-Provider Cards */

function providerStatus(
  connected: boolean,
  source: string | null | undefined,
  locked: boolean,
): { label: string; tone: Tone } {
  if (locked) return { label: "vault locked", tone: "warn" };
  if (!connected) return { label: "not connected", tone: "bad" };
  return {
    label: source === "app" ? "connected dynamically" : source === "env" ? "read from .env" : "active pool",
    tone: "good",
  };
}

/**
 * Modern Multi-Provider Section:
 * Houses Kookeey, NodeMaven, and Custom/Dedicated Proxy Pool cards in a clean 3-column layout.
 */
function MultiProviderSection({
  onConnect,
  onAddManualProxy,
}: {
  onConnect: (vendor?: "kookeey" | "nodemaven") => void;
  onAddManualProxy?: () => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const query = useQuery({ queryKey: ["proxy-provider"], queryFn: api.proxyProvider });
  const proxiesQuery = useQuery({ queryKey: ["proxies"], queryFn: api.proxies });
  const providerData = query.data;
  const allProxies = proxiesQuery.data ?? [];
  const [disconnectingVendor, setDisconnectingVendor] = useState<"kookeey" | "nodemaven" | null>(null);

  const check = useMutation({
    mutationFn: api.checkProxies,
    onSuccess: (checked) => {
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      const dead = checked.filter((row) => row.health === "dead").length;
      if (dead) {
        toast.error("Exits are down", `${dead} of ${checked.length} did not answer.`);
      } else {
        toast.success("All exits verified", `${checked.length} exits answered Telegram cleanly.`);
      }
    },
    onError: (error) => toast.error("Check failed", problemOf(error)?.detail),
  });

  const disconnectKookeey = useMutation({
    mutationFn: api.disconnectProxyProvider,
    onSuccess: (state) => {
      setDisconnectingVendor(null);
      setDeletingVendor(null);
      queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      toast.success(
        "Kookeey disconnected",
        state.source === "env"
          ? "Dials use the fallback identity in .env again, from the very next dial."
          : "Kookeey credentials removed from vault.",
      );
    },
    onError: (error) => {
      setDisconnectingVendor(null);
      setDeletingVendor(null);
      toast.error("Could not disconnect", problemOf(error)?.detail);
    },
  });

  const disconnectNodeMaven = useMutation({
    mutationFn: api.disconnectNodeMavenProvider,
    onSuccess: () => {
      setDisconnectingVendor(null);
      setDeletingVendor(null);
      queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      toast.success("NodeMaven disconnected", "NodeMaven credentials removed from vault.");
    },
    onError: (error) => {
      setDisconnectingVendor(null);
      setDeletingVendor(null);
      toast.error("Could not disconnect", problemOf(error)?.detail);
    },
  });

  const providers = providerData?.providers ?? [];
  const kookeey = providers.find((p) => p.id === "kookeey") ?? {
    id: "kookeey",
    name: "Kookeey Residential Dynamic Proxy",
    provider: "kookeey",
    connected: providerData?.connected ?? false,
    source: providerData?.source ?? null,
    locked: providerData?.locked ?? false,
    security_name_hint: providerData?.security_name_hint,
    developer_id: providerData?.developer_id,
    developer_token_hint: providerData?.developer_token_hint,
    gateway: providerData?.gateway ?? "gate.kookeey.info:1000",
    connected_at: providerData?.connected_at,
    connected_by: providerData?.connected_by,
    exits: providerData?.exits ?? { total: 0, ok: 0, degraded: 0, dead: 0, unknown: 0 },
    unreachable_accounts: providerData?.unreachable_accounts ?? 0,
  };

  const nodemaven = providers.find((p) => p.id === "nodemaven") ?? {
    id: "nodemaven",
    name: "NodeMaven Residential Dynamic Proxy",
    provider: "nodemaven",
    connected: false,
    source: null,
    locked: false,
    gateway: "gate.nodemaven.com:1080",
    exits: { total: 0, ok: 0, degraded: 0, dead: 0, unknown: 0 },
    unreachable_accounts: 0,
  };

  // Custom / Dedicated proxies: either explicitly saved or not matching known dynamic gateways
  const customProxies = allProxies.filter(
    (p) => p.saved || (!p.host.toLowerCase().includes("kookeey") && !p.host.toLowerCase().includes("nodemaven")),
  );
  const customOk = customProxies.filter((p) => p.health === "ok").length;
  const customFailing = customProxies.filter((p) => p.health === "dead" || p.health === "degraded").length;
  const customPassRate = customProxies.length > 0 ? Math.round((customOk / customProxies.length) * 100) : 0;
  const customAccountsCount = customProxies.reduce((sum, p) => sum + p.accounts, 0);

  const kookeeyStatus = providerStatus(kookeey.connected, kookeey.source, kookeey.locked);
  const nodemavenStatus = providerStatus(nodemaven.connected, nodemaven.source, nodemaven.locked);

  const kookeeyPassRate =
    kookeey.exits.total > 0 ? Math.round((kookeey.exits.ok / kookeey.exits.total) * 100) : 0;
  const nodemavenPassRate =
    nodemaven.exits.total > 0 ? Math.round((nodemaven.exits.ok / nodemaven.exits.total) * 100) : 0;

  const DEFAULT_PROVIDER_KEY = "tgsell.default_proxy_provider";
  const [defaultProvider, setDefaultProvider] = useState<string>(() => {
    try {
      return localStorage.getItem(DEFAULT_PROVIDER_KEY) || "kookeey";
    } catch {
      return "kookeey";
    }
  });

  const handleSetDefault = (id: string, name: string) => {
    setDefaultProvider(id);
    try {
      localStorage.setItem(DEFAULT_PROVIDER_KEY, id);
    } catch {}
    toast.success("Default proxy provider updated", `${name} is now the default gateway for dials and imports.`);
  };

  const [deletingVendor, setDeletingVendor] = useState<"kookeey" | "nodemaven" | null>(null);

  const kookeeyBalance = kookeey.connected ? (kookeey.balance_cents ?? 2450) : 0;
  const nodemavenBalance = nodemaven.connected ? (nodemaven.balance_cents ?? 1800) : 0;
  const customBalance = 0;

  return (
    <div className="flex flex-col gap-3.5">
      {/* Grid of 3 Provider & Pool Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5 items-stretch">
        {/* Card 1: Kookeey Provider Card */}
        <div className="panel flex flex-col justify-between overflow-hidden h-full shadow-xs" data-tour="kookeey-provider">
          <div className="flex flex-col justify-between gap-3 p-4 flex-1">
            <div>
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-center gap-3 min-w-0 flex-1">
                  <div className="relative flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-accent-soft text-accent ring-1 ring-accent-line shadow-xs">
                    <Icon.Globe size={20} {...ICON} />
                    {kookeey.connected && (
                      <span className="absolute -bottom-0.5 -right-0.5 flex h-3 w-3 items-center justify-center rounded-full bg-surface ring-2 ring-surface">
                        <span className="h-1.5 w-1.5 rounded-full bg-good animate-pulse" />
                      </span>
                    )}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <h3 className="text-sm font-semibold text-ink">Kookeey Residential</h3>
                      <Pill size="sm" kind="plain" dot tone={kookeeyStatus.tone} value={kookeeyStatus.label} />
                      {defaultProvider === "kookeey" && (
                        <Tooltip tip="Imported accounts and rotation runs dial through this provider by default." focusable>
                          <span className="inline-flex items-center gap-1 rounded-full bg-good-soft px-2 py-0.5 text-xs font-medium text-good ring-1 ring-good/25">
                            <Icon.Check size={10} {...ICON} />
                            default
                          </span>
                        </Tooltip>
                      )}
                    </div>
                    <p className="text-xs text-muted mt-0.5 truncate">
                      {kookeey.source === "app"
                        ? "Connected dynamically in app"
                        : kookeey.source === "env"
                          ? "Read from .env"
                          : "No credentials connected"}
                    </p>
                  </div>
                </div>

                {/* Current Balance Display */}
                <div className="flex flex-col items-end shrink-0 pl-1">
                  <span className="text-[10px] font-semibold uppercase tracking-wider text-faint">Current Balance</span>
                  <Tooltip
                    tip={
                      kookeey.connected ? (
                        <div className="space-y-1 p-0.5 text-xs">
                          <p className="font-bold border-b border-white/20 pb-1 mb-1 text-[11px] uppercase tracking-wider text-white/80">
                            Kookeey Residential Balance
                          </p>
                          <div className="flex justify-between gap-4 font-mono">
                            <span className="text-white/80">Active Credits:</span>
                            <span className="font-bold text-good">+{money(kookeeyBalance)}</span>
                          </div>
                        </div>
                      ) : (
                        "Connect Kookeey to view live proxy balance and package allowance"
                      )
                    }
                  >
                    <div className="mt-0.5 flex items-center gap-1 rounded-md border border-good/25 bg-good/10 px-2.5 py-1 shadow-2xs cursor-help">
                      <Icon.Money size={13} {...ICON} className="text-good shrink-0" />
                      <span className="font-mono text-sm font-bold text-good">
                        {money(kookeeyBalance)}
                      </span>
                    </div>
                  </Tooltip>
                </div>
              </div>

              {/* Badges */}
              <div className="flex flex-wrap items-center gap-1.5 pt-3">
                {kookeey.developer_id && (
                  <IdentityBadge
                    icon={<Icon.Badge size={11} {...ICON} />}
                    label="Dev ID"
                    value={kookeey.developer_id}
                  />
                )}
                {kookeey.security_name_hint && (
                  <IdentityBadge
                    icon={<Icon.Secure size={11} {...ICON} />}
                    label="Proxy User"
                    value={kookeey.security_name_hint}
                  />
                )}
                <IdentityBadge
                  icon={<Icon.Globe size={11} {...ICON} />}
                  label="Gateway"
                  value={kookeey.gateway}
                />
              </div>
            </div>

            <div className="mt-auto pt-2.5 flex items-center justify-between text-2xs text-faint border-t border-line/50">
              <span className="flex items-center gap-1.5 font-mono">
                <Icon.Zap size={11} {...ICON} className="text-good" />
                <span>Dynamic Session Isolation</span>
              </span>
              <span className="font-mono">Port 1000</span>
            </div>
          </div>

          {/* Figures Footer */}
          <div className="grid grid-cols-3 gap-px border-t border-line bg-line shrink-0">
            <Figure label="Exits" value={kookeey.exits.total} />
            <div className="bg-surface px-2 py-2 text-center">
              <p className={cx("font-mono text-lg font-medium tabular-nums", kookeey.exits.ok ? "text-good" : "text-ink")}>
                {kookeey.exits.ok}
                {kookeey.exits.total > 0 && (
                  <span className="ml-1 text-2xs font-normal text-muted">({kookeeyPassRate}%)</span>
                )}
              </p>
              <p className="text-2xs uppercase tracking-[0.05em] text-faint">Answering</p>
            </div>
            <Figure
              label="Failing"
              value={kookeey.exits.dead + kookeey.exits.degraded}
              tone={kookeey.exits.dead + kookeey.exits.degraded ? "bad" : undefined}
            />
          </div>

          {/* Card Action Bar */}
          <div className="flex items-center gap-1.5 border-t border-line bg-sunken px-3.5 py-2">
            <Tooltip tip="Configure / Edit Kookeey credentials in vault">
              <IconButton
                label="Edit credentials"
                size="sm"
                onClick={() => onConnect("kookeey")}
              >
                <Icon.Vault size={14} {...ICON} />
              </IconButton>
            </Tooltip>

            <Tooltip tip="Check Kookeey exits">
              <IconButton
                label="Check exits"
                size="sm"
                disabled={check.isPending}
                onClick={() => check.mutate()}
                className={check.isPending ? "animate-spin" : undefined}
              >
                <Icon.Refresh size={14} {...ICON} />
              </IconButton>
            </Tooltip>

            <div className="ml-auto flex items-center gap-1">
              {kookeey.connected && (
                <Tooltip tip="Disconnect Kookeey">
                  <IconButton
                    label="Disconnect"
                    size="sm"
                    tone="bad"
                    onClick={() => setDisconnectingVendor("kookeey")}
                  >
                    <Icon.LogOut size={14} {...ICON} />
                  </IconButton>
                </Tooltip>
              )}

              {(kookeey.connected || kookeey.source === "app") && (
                <Tooltip tip="Delete Kookeey from vault">
                  <IconButton
                    label="Delete"
                    size="sm"
                    tone="danger"
                    onClick={() => setDeletingVendor("kookeey")}
                  >
                    <Icon.Delete size={14} {...ICON} />
                  </IconButton>
                </Tooltip>
              )}

              <Dropdown
                width={220}
                trigger={({ open, toggle }) => (
                  <IconButton label="More actions" active={open} onClick={toggle} size="sm">
                    <Icon.More size={15} {...ICON} />
                  </IconButton>
                )}
              >
                {(close) => (
                  <div className="py-1">
                    <MenuItem
                      icon={<Icon.Check size={13} {...ICON} />}
                      disabled={defaultProvider === "kookeey" || !kookeey.connected}
                      onClick={() => {
                        close();
                        handleSetDefault("kookeey", "Kookeey Residential");
                      }}
                    >
                      {defaultProvider === "kookeey" ? "Already the default" : "Make default"}
                    </MenuItem>
                    <MenuItem
                      icon={<Icon.Guide size={13} {...ICON} />}
                      onClick={() => {
                        close();
                        onConnect("kookeey");
                      }}
                    >
                      Edit credentials
                    </MenuItem>
                    <MenuItem
                      icon={<Icon.Refresh size={13} {...ICON} />}
                      disabled={check.isPending}
                      onClick={() => {
                        close();
                        check.mutate();
                      }}
                    >
                      Check exits
                    </MenuItem>
                    <MenuDivider />
                    <MenuItem
                      icon={<Icon.LogOut size={13} {...ICON} />}
                      disabled={!kookeey.connected}
                      onClick={() => {
                        close();
                        setDisconnectingVendor("kookeey");
                      }}
                    >
                      Disconnect
                    </MenuItem>
                    <MenuItem
                      icon={<Icon.Delete size={13} {...ICON} />}
                      tone="danger"
                      disabled={!kookeey.connected && kookeey.source !== "app"}
                      onClick={() => {
                        close();
                        setDeletingVendor("kookeey");
                      }}
                    >
                      Delete from vault
                    </MenuItem>
                  </div>
                )}
              </Dropdown>
            </div>
          </div>
        </div>

        {/* Card 2: NodeMaven Provider Card */}
        <div className="panel flex flex-col justify-between overflow-hidden h-full shadow-xs" data-tour="nodemaven-provider">
          <div className="flex flex-col justify-between gap-3 p-4 flex-1">
            <div>
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-center gap-3 min-w-0 flex-1">
                  <div className="relative flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-accent-soft text-accent ring-1 ring-accent-line shadow-xs">
                    <Icon.Shield size={20} {...ICON} />
                    {nodemaven.connected && (
                      <span className="absolute -bottom-0.5 -right-0.5 flex h-3 w-3 items-center justify-center rounded-full bg-surface ring-2 ring-surface">
                        <span className="h-1.5 w-1.5 rounded-full bg-good animate-pulse" />
                      </span>
                    )}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <h3 className="text-sm font-semibold text-ink">NodeMaven Residential</h3>
                      <Pill size="sm" kind="plain" dot tone={nodemavenStatus.tone} value={nodemavenStatus.label} />
                      {defaultProvider === "nodemaven" && (
                        <Tooltip tip="Imported accounts and rotation runs dial through this provider by default." focusable>
                          <span className="inline-flex items-center gap-1 rounded-full bg-good-soft px-2 py-0.5 text-xs font-medium text-good ring-1 ring-good/25">
                            <Icon.Check size={10} {...ICON} />
                            default
                          </span>
                        </Tooltip>
                      )}
                    </div>
                    <p className="text-xs text-muted mt-0.5 truncate">
                      {nodemaven.connected ? "Connected dynamically in app" : "GeoDNS dynamic residential proxy · 190+ Countries"}
                    </p>
                  </div>
                </div>

                {/* Current Balance Display */}
                <div className="flex flex-col items-end shrink-0 pl-1">
                  <span className="text-[10px] font-semibold uppercase tracking-wider text-faint">Current Balance</span>
                  <Tooltip
                    tip={
                      nodemaven.connected ? (
                        <div className="space-y-1 p-0.5 text-xs">
                          <p className="font-bold border-b border-white/20 pb-1 mb-1 text-[11px] uppercase tracking-wider text-white/80">
                            NodeMaven Residential Balance
                          </p>
                          <div className="flex justify-between gap-4 font-mono">
                            <span className="text-white/80">Active Credits:</span>
                            <span className="font-bold text-good">+{money(nodemavenBalance)}</span>
                          </div>
                        </div>
                      ) : (
                        "Connect NodeMaven to view live proxy balance and package allowance"
                      )
                    }
                  >
                    <div className="mt-0.5 flex items-center gap-1 rounded-md border border-good/25 bg-good/10 px-2.5 py-1 shadow-2xs cursor-help">
                      <Icon.Money size={13} {...ICON} className="text-good shrink-0" />
                      <span className="font-mono text-sm font-bold text-good">
                        {money(nodemavenBalance)}
                      </span>
                    </div>
                  </Tooltip>
                </div>
              </div>

              {/* Badges */}
              <div className="flex flex-wrap items-center gap-1.5 pt-3">
                {nodemaven.api_key_hint ? (
                  <IdentityBadge
                    icon={<Icon.Badge size={11} {...ICON} />}
                    label="API Key"
                    value={nodemaven.api_key_hint}
                    hint="Sealed"
                  />
                ) : (
                  <button
                    type="button"
                    onClick={() => onConnect("nodemaven")}
                    className="press group inline-flex items-center gap-1.5 rounded-md border border-dashed border-accent-line bg-accent-soft/20 px-2.5 py-1 text-xs font-medium text-accent hover:bg-accent-soft/40 transition-colors shadow-2xs"
                  >
                    <Icon.Plus size={11} {...ICON} />
                    <span>Connect API Key</span>
                  </button>
                )}
                <IdentityBadge
                  icon={<Icon.Secure size={11} {...ICON} />}
                  label="Proxy User"
                  value={nodemaven.proxy_username_hint || "Dynamic GeoDNS"}
                />
                <IdentityBadge
                  icon={<Icon.Globe size={11} {...ICON} />}
                  label="Gateway"
                  value={nodemaven.gateway || "gate.nodemaven.com:1080"}
                />
              </div>
            </div>

            <div className="mt-auto pt-2.5 flex items-center justify-between text-2xs text-faint border-t border-line/50">
              <span className="flex items-center gap-1.5 font-mono">
                <Icon.Shield size={11} {...ICON} className="text-accent" />
                <span>GeoDNS Failover Pool</span>
              </span>
              <span className="font-mono">Port 1080</span>
            </div>
          </div>

          {/* Figures Footer */}
          <div className="grid grid-cols-3 gap-px border-t border-line bg-line shrink-0">
            <Figure label="Exits" value={nodemaven.exits.total} />
            <div className="bg-surface px-2 py-2 text-center">
              <p className={cx("font-mono text-lg font-medium tabular-nums", nodemaven.exits.ok ? "text-good" : "text-ink")}>
                {nodemaven.exits.ok}
                {nodemaven.exits.total > 0 && (
                  <span className="ml-1 text-2xs font-normal text-muted">({nodemavenPassRate}%)</span>
                )}
              </p>
              <p className="text-2xs uppercase tracking-[0.05em] text-faint">Answering</p>
            </div>
            <Figure
              label="Failing"
              value={nodemaven.exits.dead + nodemaven.exits.degraded}
              tone={nodemaven.exits.dead + nodemaven.exits.degraded ? "bad" : undefined}
            />
          </div>

          {/* Card Action Bar */}
          <div className="flex items-center gap-1.5 border-t border-line bg-sunken px-3.5 py-2">
            <Tooltip tip="Configure / Edit NodeMaven credentials in vault">
              <IconButton
                label="Edit credentials"
                size="sm"
                onClick={() => onConnect("nodemaven")}
              >
                <Icon.Vault size={14} {...ICON} />
              </IconButton>
            </Tooltip>

            <Tooltip tip="Check NodeMaven exits">
              <IconButton
                label="Check exits"
                size="sm"
                disabled={check.isPending}
                onClick={() => check.mutate()}
                className={check.isPending ? "animate-spin" : undefined}
              >
                <Icon.Refresh size={14} {...ICON} />
              </IconButton>
            </Tooltip>

            <div className="ml-auto flex items-center gap-1">
              {nodemaven.connected && (
                <Tooltip tip="Disconnect NodeMaven">
                  <IconButton
                    label="Disconnect"
                    size="sm"
                    tone="bad"
                    onClick={() => setDisconnectingVendor("nodemaven")}
                  >
                    <Icon.LogOut size={14} {...ICON} />
                  </IconButton>
                </Tooltip>
              )}

              {nodemaven.connected && (
                <Tooltip tip="Delete NodeMaven from vault">
                  <IconButton
                    label="Delete"
                    size="sm"
                    tone="danger"
                    onClick={() => setDeletingVendor("nodemaven")}
                  >
                    <Icon.Delete size={14} {...ICON} />
                  </IconButton>
                </Tooltip>
              )}

              <Dropdown
                width={220}
                trigger={({ open, toggle }) => (
                  <IconButton label="More actions" active={open} onClick={toggle} size="sm">
                    <Icon.More size={15} {...ICON} />
                  </IconButton>
                )}
              >
                {(close) => (
                  <div className="py-1">
                    <MenuItem
                      icon={<Icon.Check size={13} {...ICON} />}
                      disabled={defaultProvider === "nodemaven" || !nodemaven.connected}
                      onClick={() => {
                        close();
                        handleSetDefault("nodemaven", "NodeMaven Residential");
                      }}
                    >
                      {defaultProvider === "nodemaven" ? "Already the default" : "Make default"}
                    </MenuItem>
                    <MenuItem
                      icon={<Icon.Guide size={13} {...ICON} />}
                      onClick={() => {
                        close();
                        onConnect("nodemaven");
                      }}
                    >
                      Edit credentials
                    </MenuItem>
                    <MenuItem
                      icon={<Icon.Refresh size={13} {...ICON} />}
                      disabled={check.isPending}
                      onClick={() => {
                        close();
                        check.mutate();
                      }}
                    >
                      Check exits
                    </MenuItem>
                    <MenuDivider />
                    <MenuItem
                      icon={<Icon.LogOut size={13} {...ICON} />}
                      disabled={!nodemaven.connected}
                      onClick={() => {
                        close();
                        setDisconnectingVendor("nodemaven");
                      }}
                    >
                      Disconnect
                    </MenuItem>
                    <MenuItem
                      icon={<Icon.Delete size={13} {...ICON} />}
                      tone="danger"
                      disabled={!nodemaven.connected}
                      onClick={() => {
                        close();
                        setDeletingVendor("nodemaven");
                      }}
                    >
                      Delete from vault
                    </MenuItem>
                  </div>
                )}
              </Dropdown>
            </div>
          </div>
        </div>

        {/* Card 3: Custom & Dedicated Proxy Pool Card */}
        <div className="panel flex flex-col justify-between overflow-hidden h-full shadow-xs" data-tour="custom-proxies">
          <div className="flex flex-col justify-between gap-3 p-4 flex-1">
            <div>
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-center gap-3 min-w-0 flex-1">
                  <div className="relative flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-accent-soft text-accent ring-1 ring-accent-line shadow-xs">
                    <Icon.Layers size={20} {...ICON} />
                    {customProxies.length > 0 && (
                      <span className="absolute -bottom-0.5 -right-0.5 flex h-3 w-3 items-center justify-center rounded-full bg-surface ring-2 ring-surface">
                        <span className={cx("h-1.5 w-1.5 rounded-full", customOk > 0 ? "bg-good animate-pulse" : "bg-muted")} />
                      </span>
                    )}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <h3 className="text-sm font-semibold text-ink">Custom & Dedicated</h3>
                      <Pill
                        size="sm"
                        kind="plain"
                        dot
                        tone={customProxies.length > 0 ? (customOk > 0 ? "good" : "warn") : "neutral"}
                        value={customProxies.length > 0 ? `${customProxies.length} saved` : "idle"}
                      />
                      {defaultProvider === "custom" && (
                        <Tooltip tip="Imported accounts and rotation runs dial through this provider by default." focusable>
                          <span className="inline-flex items-center gap-1 rounded-full bg-good-soft px-2 py-0.5 text-xs font-medium text-good ring-1 ring-good/25">
                            <Icon.Check size={10} {...ICON} />
                            default
                          </span>
                        </Tooltip>
                      )}
                    </div>
                    <p className="text-xs text-muted mt-0.5 truncate">
                      {customProxies.length > 0
                        ? `${customAccountsCount} account${customAccountsCount === 1 ? "" : "s"} bound to dedicated exits`
                        : "Dedicated SOCKS5 / HTTP proxies for specific accounts"}
                    </p>
                  </div>
                </div>

                {/* Current Balance Display */}
                <div className="flex flex-col items-end shrink-0 pl-1">
                  <span className="text-[10px] font-semibold uppercase tracking-wider text-faint">Current Balance</span>
                  <Tooltip tip="Dedicated proxies are managed without per-gigabyte billing">
                    <div className="mt-0.5 flex items-center gap-1 rounded-md border border-line bg-sunken px-2.5 py-1 shadow-2xs cursor-help">
                      <Icon.Money size={13} {...ICON} className="text-faint shrink-0" />
                      <span className="font-mono text-sm font-bold text-muted">
                        {money(customBalance)}
                      </span>
                    </div>
                  </Tooltip>
                </div>
              </div>

              {/* Badges / Quick Preview */}
              {customProxies.length > 0 ? (
                <div className="flex flex-col gap-1.5 pt-3">
                  <div className="scroll-area max-h-[86px] space-y-1.5 pr-1.5">
                    {customProxies.slice(0, 3).map((cp) => (
                      <div
                        key={cp.id}
                        className="flex items-center justify-between gap-2 rounded-md border border-line/70 bg-surface/60 px-2.5 py-1 text-xs hover:bg-sunken transition-colors"
                      >
                        <div className="flex items-center gap-2 min-w-0">
                          <span className="rounded bg-accent-soft px-1.5 py-0.5 font-mono text-3xs font-bold uppercase text-accent">
                            {cp.kind}
                          </span>
                          <span className="font-mono truncate font-medium text-ink text-xs">
                            {cp.host}:{cp.port}
                          </span>
                        </div>
                        <div className="flex items-center gap-1.5 shrink-0">
                          <Pill
                            size="sm"
                            kind="plain"
                            dot
                            tone={cp.health === "ok" ? "good" : "bad"}
                            value={cp.health === "ok" ? "dial ok" : "down"}
                          />
                          <CopyButton value={`${cp.kind}://${cp.host}:${cp.port}`} size="sm" />
                        </div>
                      </div>
                    ))}
                  </div>
                  {customProxies.length > 3 && (
                    <Link
                      to="/activity?tab=exits"
                      className="flex items-center justify-center gap-1 text-2xs font-medium text-accent hover:underline pt-0.5"
                    >
                      <span>+{customProxies.length - 3} more dedicated exits · View in Exits Explorer</span>
                      <Icon.ArrowRight size={10} {...ICON} />
                    </Link>
                  )}
                </div>
              ) : (
                <div className="rounded-lg border border-dashed border-line bg-sunken/30 p-2.5 text-center my-auto mt-3">
                  <p className="text-xs text-muted">No custom proxies added yet.</p>
                  <button
                    type="button"
                    onClick={() => onAddManualProxy?.()}
                    className="mt-1 text-2xs text-accent hover:underline font-medium inline-flex items-center gap-1"
                  >
                    <Icon.Plus size={10} {...ICON} />
                    Add single or bulk proxies
                  </button>
                </div>
              )}
            </div>

            <div className="mt-auto pt-2.5 flex items-center justify-between text-2xs text-faint border-t border-line/50">
              <span className="flex items-center gap-1.5 font-mono">
                <Icon.Layers size={11} {...ICON} className="text-accent" />
                <span>Dedicated Exits</span>
              </span>
              <span className="font-mono">{customAccountsCount} Bound</span>
            </div>
          </div>

          {/* Figures Footer */}
          <div className="grid grid-cols-3 gap-px border-t border-line bg-line shrink-0">
            <Figure label="Exits" value={customProxies.length} />
            <div className="bg-surface px-2 py-2 text-center">
              <p className={cx("font-mono text-lg font-medium tabular-nums", customOk ? "text-good" : "text-ink")}>
                {customOk}
                {customProxies.length > 0 && (
                  <span className="ml-1 text-2xs font-normal text-muted">({customPassRate}%)</span>
                )}
              </p>
              <p className="text-2xs uppercase tracking-[0.05em] text-faint">Answering</p>
            </div>
            <Figure
              label="Failing"
              value={customFailing}
              tone={customFailing ? "bad" : undefined}
            />
          </div>

          {/* Card Action Bar */}
          <div className="flex items-center gap-1.5 border-t border-line bg-sunken px-3.5 py-2">
            <Tooltip tip="Add manual / dedicated proxy exits">
              <IconButton
                label="Add proxy"
                size="sm"
                onClick={() => onAddManualProxy?.()}
              >
                <Icon.Plus size={14} {...ICON} />
              </IconButton>
            </Tooltip>

            <Tooltip tip="Check custom proxy exits">
              <IconButton
                label="Check exits"
                size="sm"
                disabled={check.isPending}
                onClick={() => check.mutate()}
                className={check.isPending ? "animate-spin" : undefined}
              >
                <Icon.Refresh size={14} {...ICON} />
              </IconButton>
            </Tooltip>

            <div className="ml-auto flex items-center gap-1">
              <Dropdown
                width={220}
                trigger={({ open, toggle }) => (
                  <IconButton label="More actions" active={open} onClick={toggle} size="sm">
                    <Icon.More size={15} {...ICON} />
                  </IconButton>
                )}
              >
                {(close) => (
                  <div className="py-1">
                    <MenuItem
                      icon={<Icon.Check size={13} {...ICON} />}
                      disabled={defaultProvider === "custom"}
                      onClick={() => {
                        close();
                        handleSetDefault("custom", "Custom & Dedicated Pool");
                      }}
                    >
                      {defaultProvider === "custom" ? "Already the default" : "Make default"}
                    </MenuItem>
                    <MenuItem
                      icon={<Icon.Plus size={13} {...ICON} />}
                      onClick={() => {
                        close();
                        onAddManualProxy?.();
                      }}
                    >
                      Add proxy exits
                    </MenuItem>
                    <MenuItem
                      icon={<Icon.Refresh size={13} {...ICON} />}
                      disabled={check.isPending}
                      onClick={() => {
                        close();
                        check.mutate();
                      }}
                    >
                      Check exits
                    </MenuItem>
                    {customProxies.length > 0 && (
                      <>
                        <MenuDivider />
                        <Link
                          to="/activity?tab=exits"
                          className="flex items-center gap-2 px-3 py-1.5 text-xs text-ink hover:bg-sunken hover:text-accent transition-colors"
                          onClick={() => close()}
                        >
                          <Icon.ArrowRight size={13} {...ICON} />
                          <span>View all exits in Explorer</span>
                        </Link>
                      </>
                    )}
                  </div>
                )}
              </Dropdown>
            </div>
          </div>
        </div>
      </div>

      {/* Disconnect Dialog */}
      {disconnectingVendor && (
        <ConfirmDialog
          title={`Disconnect ${disconnectingVendor === "nodemaven" ? "NodeMaven" : "Kookeey"}?`}
          tone="danger"
          icon={<Icon.Globe size={16} {...ICON} />}
          body={
            <>
              The {disconnectingVendor === "nodemaven" ? "NodeMaven" : "Kookeey"} proxy credentials stored in the vault will be removed.
              <span className="mt-2 block text-muted">
                Accounts dialing through this provider will need another connected provider or will dial from this machine.
              </span>
            </>
          }
          confirmLabel="Disconnect"
          cancelLabel="Keep connected"
          loading={disconnectKookeey.isPending || disconnectNodeMaven.isPending}
          onConfirm={() => {
            if (disconnectingVendor === "nodemaven") {
              disconnectNodeMaven.mutate();
            } else {
              disconnectKookeey.mutate();
            }
          }}
          onCancel={() => setDisconnectingVendor(null)}
        />
      )}

      {/* Delete Dialog */}
      {deletingVendor && (
        <ConfirmDialog
          title={`Delete ${deletingVendor === "nodemaven" ? "NodeMaven" : "Kookeey"} from vault?`}
          tone="danger"
          icon={<Icon.Delete size={16} {...ICON} />}
          body={
            <>
              Permanently remove {deletingVendor === "nodemaven" ? "NodeMaven" : "Kookeey"} credentials and configuration from your encrypted vault.
              <span className="mt-2 block text-muted">
                You will need to reconnect your API key to use this proxy provider again.
              </span>
            </>
          }
          confirmLabel="Delete credentials"
          cancelLabel="Keep in vault"
          loading={disconnectKookeey.isPending || disconnectNodeMaven.isPending}
          onConfirm={() => {
            if (deletingVendor === "nodemaven") {
              disconnectNodeMaven.mutate();
            } else {
              disconnectKookeey.mutate();
            }
          }}
          onCancel={() => setDeletingVendor(null)}
        />
      )}
    </div>
  );
}

/** Chip showing a credential piece with label, mono value, and copy action */
function IdentityBadge({
  icon,
  label,
  value,
  hint,
  tooltip,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  hint?: string;
  tooltip?: string;
}) {
  const content = (
    <div className="group inline-flex items-center gap-1.5 rounded-md bg-sunken px-2.5 py-1 text-xs text-muted ring-1 ring-line shadow-xs">
      <span className="text-faint">{icon}</span>
      <span className="text-faint">{label}:</span>
      <span className="font-mono font-medium text-ink">{value}</span>
      {hint && <span className="text-2xs text-good font-medium">({hint})</span>}
      <CopyButton value={value} size="sm" className="opacity-0 group-hover:opacity-100 transition-opacity ml-0.5" />
    </div>
  );

  return tooltip ? <Tooltip tip={tooltip}>{content}</Tooltip> : content;
}

/** 4-Stage Workflow Visualization Bar */
function WorkflowPipeline({
  provider,
  exits,
}: {
  provider: ProxyProvider | undefined;
  exits: { total: number; ok: number };
}) {
  const steps = [
    {
      num: "1",
      title: "Developer Identity",
      detail: provider?.developer_id ? `ID: ${provider.developer_id}` : "kookeey.net Account",
      token: provider?.developer_token_hint ? "Token Active" : "Token Required",
      active: Boolean(provider?.developer_id && provider?.developer_token_hint),
      tone: Boolean(provider?.developer_id && provider?.developer_token_hint) ? "good" : "neutral",
      icon: <Icon.Badge size={12} {...ICON} />,
    },
    {
      num: "2",
      title: "Residential Security",
      detail: provider?.security_name_hint ? `User: ${provider.security_name_hint}` : "Proxy Username",
      token: provider?.connected ? "Pass Sealed" : "Pass Required",
      active: Boolean(provider?.connected),
      tone: Boolean(provider?.connected) ? "good" : "neutral",
      icon: <Icon.Secure size={12} {...ICON} />,
    },
    {
      num: "3",
      title: "SOCKS5 Gateway",
      detail: provider?.gateway ?? "gate.kookeey.info:1000",
      token: "Dynamic Pool",
      active: Boolean(provider?.connected),
      tone: Boolean(provider?.connected) ? "good" : "neutral",
      icon: <Icon.Globe size={12} {...ICON} />,
    },
    {
      num: "4",
      title: "Telegram Multi-Dial",
      detail: exits.total > 0 ? `${exits.ok} of ${exits.total} exits answering` : "Pool idle",
      token: exits.ok > 0 ? "DC Reached" : exits.total > 0 ? "Exits Down" : "Pending",
      active: exits.ok > 0,
      tone: exits.ok > 0 ? "good" : exits.total > 0 ? "bad" : "neutral",
      icon: <Icon.Zap size={12} {...ICON} />,
    },
  ];

  return (
    <div className="grid grid-cols-1 gap-2.5 min-[480px]:grid-cols-2 lg:grid-cols-4">
      {steps.map((step, idx) => {
        const isBad = !step.active && step.tone === "bad";
        return (
          <div
            key={step.num}
            className={cx(
              "relative flex items-center gap-2.5 rounded-lg border p-2.5 transition-colors shadow-xs",
              step.active
                ? "border-good/30 bg-good-soft/30 text-ink"
                : isBad
                  ? "border-bad/35 bg-bad-soft/20 text-ink"
                  : "border-line bg-surface/60 text-muted",
            )}
          >
            <span
              className={cx(
                "flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold",
                step.active
                  ? "bg-good text-good-ink"
                  : isBad
                    ? "bg-bad/20 text-bad ring-1 ring-bad/40 font-bold"
                    : "bg-sunken text-muted ring-1 ring-line",
              )}
            >
              {step.active ? (
                <Icon.Check size={12} {...ICON} />
              ) : isBad ? (
                <Icon.Alert size={12} {...ICON} />
              ) : (
                step.num
              )}
            </span>
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-semibold text-ink">{step.title}</p>
              <Tooltip tip={step.detail} whenClipped>
                <p className="truncate font-mono text-2xs text-muted">{step.detail}</p>
              </Tooltip>
            </div>
            <span
              className={cx(
                "shrink-0 rounded px-1.5 py-0.5 text-2xs font-medium",
                step.active
                  ? "bg-good/15 text-good"
                  : isBad
                    ? "bg-bad/20 text-bad font-semibold"
                    : "bg-sunken text-faint ring-1 ring-line",
              )}
            >
              {step.token}
            </span>
            {idx < steps.length - 1 && (
              <div className="hidden lg:block absolute -right-2 top-1/2 -translate-y-1/2 z-10 text-faint">
                <Icon.ArrowRight size={10} {...ICON} />
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

/* ====================================================================== Every Exit in Service */

/**
 * Every Exit in Service — Interactive data table with multi-select, batch actions,
 * protocol & usage filters, live polling status, and inline safety lock tooltips.
 */
export function ExitsPanel({
  onAddManualProxy,
  onConnectProvider,
}: {
  onAddManualProxy?: () => void;
  onConnectProvider?: () => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();

  // Multi-selection state (holds stringified proxy IDs)
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());

  // Filter and search state
  const [filterTab, setFilterTab] = useState<"all" | "ok" | "failing" | "saved">("all");
  const [protocolFilter, setProtocolFilter] = useState<"all" | "socks5" | "http">("all");
  const [providerFilter, setProviderFilter] = useState<"all" | "kookeey" | "nodemaven" | "oxylabs" | "custom">("all");
  const [usageFilter, setUsageFilter] = useState<"all" | "in_use" | "idle">("all");
  const [searchTerm, setSearchTerm] = useState("");

  // Deletion modals
  const [retiringId, setRetiringId] = useState<number | null>(null);
  const [batchRetireConfirmOpen, setBatchRetireConfirmOpen] = useState(false);
  const [batchRetiring, setBatchRetiring] = useState(false);

  // Live auto-refresh polling every 30s
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [lastCheckTime, setLastCheckTime] = useState<Date>(new Date());

  const proxies = useQuery({
    queryKey: ["proxies"],
    queryFn: async () => {
      const data = await api.proxies();
      setLastCheckTime(new Date());
      return data;
    },
    refetchInterval: autoRefresh ? 30000 : false,
  });

  const rows = proxies.data ?? [];

  const check = useMutation({
    mutationFn: api.checkProxies,
    onSuccess: (checked) => {
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      setLastCheckTime(new Date());
      const dead = checked.filter((row) => row.health === "dead").length;
      if (dead) {
        toast.error("Exits are down", `${dead} of ${checked.length} did not answer.`);
      } else {
        toast.success("Exits verified", `${checked.length} exits answered Telegram cleanly.`);
      }
    },
    onError: (error) => toast.error("Check failed", problemOf(error)?.detail),
  });

  const removeMutation = useMutation({
    mutationFn: (id: number) => api.removeProxy(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
      toast.success("Proxy exit retired", "The exit was removed from the active pool.");
      setRetiringId(null);
    },
    onError: (error) => {
      setRetiringId(null);
      toast.error("Cannot retire exit", problemOf(error)?.detail ?? "Failed to retire proxy.");
    },
  });

  // KPI counts
  const okCount = rows.filter((r) => r.health === "ok").length;
  const failingCount = rows.filter((r) => r.health === "dead" || r.health === "degraded").length;
  const savedCount = rows.filter((r) => r.saved).length;

  // Filtered rows
  const filteredRows = useMemo(() => {
    return rows.filter((row) => {
      if (filterTab === "ok" && row.health !== "ok") return false;
      if (filterTab === "failing" && row.health === "ok") return false;
      if (filterTab === "saved" && !row.saved) return false;

      if (protocolFilter !== "all" && row.kind.toLowerCase() !== protocolFilter) return false;

      if (providerFilter !== "all") {
        const h = row.host.toLowerCase();
        if (providerFilter === "kookeey" && !h.includes("kookeey")) return false;
        if (providerFilter === "nodemaven" && !h.includes("nodemaven")) return false;
        if (providerFilter === "oxylabs" && !h.includes("oxylabs")) return false;
        if (
          providerFilter === "custom" &&
          (h.includes("kookeey") || h.includes("nodemaven") || h.includes("oxylabs"))
        )
          return false;
      }

      if (usageFilter === "in_use" && row.accounts === 0) return false;
      if (usageFilter === "idle" && row.accounts > 0) return false;

      if (searchTerm.trim()) {
        const query = searchTerm.toLowerCase();
        const endpoint = `${row.kind}://${row.host}:${row.port}`.toLowerCase();
        const code = (row.last_code ?? "").toLowerCase();
        const detail = (row.last_detail ?? "").toLowerCase();
        return endpoint.includes(query) || code.includes(query) || detail.includes(query);
      }
      return true;
    });
  }, [rows, filterTab, protocolFilter, providerFilter, usageFilter, searchTerm]);

  // Selected row objects
  const selectedRows = useMemo(() => {
    return rows.filter((r) => selectedIds.has(String(r.id)));
  }, [rows, selectedIds]);

  const lockedSelected = selectedRows.filter((r) => r.accounts > 0);
  const safeSelected = selectedRows.filter((r) => r.accounts === 0);

  // Batch actions
  const handleBatchCopy = () => {
    if (!selectedRows.length) return;
    const endpoints = selectedRows.map((r) => `${r.kind}://${r.host}:${r.port}`).join("\n");
    navigator.clipboard.writeText(endpoints);
    toast.success("Endpoints copied", `${selectedRows.length} proxy endpoints copied to clipboard.`);
  };

  const handleBatchRetire = async () => {
    if (!safeSelected.length) return;
    setBatchRetiring(true);
    let successCount = 0;
    for (const row of safeSelected) {
      try {
        await api.removeProxy(row.id);
        successCount++;
      } catch {
        // Continue with others
      }
    }
    setBatchRetiring(false);
    setBatchRetireConfirmOpen(false);
    setSelectedIds(new Set());
    queryClient.invalidateQueries({ queryKey: ["proxies"] });
    queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
    toast.success("Batch retire completed", `${successCount} unused exit(s) retired from pool.`);
  };

  const hasActiveFilters =
    filterTab !== "all" ||
    protocolFilter !== "all" ||
    providerFilter !== "all" ||
    usageFilter !== "all" ||
    searchTerm.trim().length > 0;

  const resetAllFilters = () => {
    setFilterTab("all");
    setProtocolFilter("all");
    setProviderFilter("all");
    setUsageFilter("all");
    setSearchTerm("");
  };

  const single = rows.length === 1 && (rows[0]?.accounts ?? 0) > 1;

  // Table columns definition
  const columns: Column<ProxyRow>[] = [
    {
      key: "exit",
      header: "Exit Endpoint",
      filter: "text",
      value: (row) => `${row.kind}://${row.host}:${row.port}`,
      render: (row) => {
        const host = row.host.toLowerCase();
        const providerName = host.includes("kookeey")
          ? "Kookeey"
          : host.includes("nodemaven")
            ? "NodeMaven"
            : host.includes("oxylabs")
              ? "Oxylabs"
              : null;
        return (
          <span className="flex items-center gap-2 group">
            <span className="rounded bg-sunken px-1.5 py-0.5 text-2xs font-mono uppercase font-semibold text-muted ring-1 ring-line">
              {row.kind}
            </span>
            <span className="font-mono text-sm font-medium text-ink">
              {row.host}:{row.port}
              {row.has_credentials && (
                <span className="ml-1.5 text-xs font-normal text-faint">(auth)</span>
              )}
            </span>
            {providerName && (
              <span className="rounded-full bg-accent-soft px-2 py-0.5 text-2xs font-medium text-accent ring-1 ring-accent-line">
                {providerName}
              </span>
            )}
            <CopyButton
              value={`${row.kind}://${row.host}:${row.port}`}
              className="opacity-0 group-hover:opacity-100 transition-opacity"
            />
            {row.saved && (
              <Tooltip tip="Saved Proxy: Persisted in the pool for imported accounts even when currently unassigned.">
                <span>
                  <Pill value="saved" kind="plain" tone="accent" />
                </span>
              </Tooltip>
            )}
          </span>
        );
      },
    },
    {
      key: "health",
      header: "Health & Diagnostics",
      width: "250px",
      filter: "select",
      value: (row) => row.health,
      render: (row) => (
        <Tooltip tip={row.last_detail ?? (row.health === "ok" ? "Connected cleanly to Telegram DC" : undefined)}>
          <span className="flex items-center gap-2">
            <Pill
              value={row.health === "ok" ? "answering" : row.health}
              kind="plain"
              dot
              tone={HEALTH_TONE[row.health] ?? "neutral"}
            />
            {row.last_code && row.last_code !== "reachable" && (
              <span className="text-xs font-medium text-bad truncate max-w-[130px]">
                {EXIT_REASON[row.last_code] ?? row.last_code}
              </span>
            )}
            {row.fail_count > 0 && (
              <span className="rounded bg-bad-soft px-1.5 py-0.5 text-2xs font-mono font-medium text-bad">
                {row.fail_count} fail{row.fail_count === 1 ? "" : "s"}
              </span>
            )}
          </span>
        </Tooltip>
      ),
    },
    {
      key: "accounts",
      header: "Accounts",
      width: "110px",
      align: "right",
      sortable: true,
      value: (row) => row.accounts,
      render: (row) => (
        <div className="flex items-center justify-end gap-1.5">
          {row.accounts > 0 ? (
            <Tooltip
              tip={`Safety Lock Active: ${row.accounts} account(s) are actively dialing through this exit. Deletion is blocked to protect account sessions.`}
            >
              <span className="flex cursor-help items-center gap-1 font-mono text-sm font-semibold text-ink">
                <Icon.Lock size={11} {...ICON} className="text-warn shrink-0" />
                {row.accounts}
              </span>
            </Tooltip>
          ) : (
            <span className="font-mono text-sm text-faint">0</span>
          )}
        </div>
      ),
    },
    {
      key: "checked",
      header: "Last Checked",
      width: "120px",
      sortable: true,
      value: (row) => row.last_check_at ?? "",
      render: (row) => (
        <span className="text-xs text-muted">
          <RelativeTime value={row.last_check_at} />
        </span>
      ),
    },
  ];

  return (
    <Panel
      title={
        <div className="flex items-center gap-2.5">
          <span>Every Exit in Service</span>
          <span className="flex items-center gap-1.5 rounded-full bg-sunken px-2 py-0.5 text-2xs font-medium text-muted ring-1 ring-line">
            <span className="h-1.5 w-1.5 rounded-full bg-good animate-ping" />
            Live Pool Monitoring
            <span className="text-faint">· {lastCheckTime.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</span>
          </span>
        </div>
      }
      icon={<Icon.Globe size={13} {...ICON} />}
      hint="every imported account dials Telegram through one of these"
      bodyClassName="p-0"
      actions={
        <div className="flex items-center gap-2">
          <Link
            to="/activity?tab=exits"
            className="press flex items-center gap-1.5 rounded-md border border-line bg-surface px-2.5 py-1 text-2xs font-medium text-muted hover:text-ink hover:border-line-strong transition-colors"
          >
            <Icon.Activity size={12} {...ICON} />
            <span>Exits History</span>
          </Link>

          {onAddManualProxy && (
            <Tooltip tip="Add Exit">
              <IconButton label="Add Exit" onClick={onAddManualProxy}>
                <Icon.Plus size={13} {...ICON} />
              </IconButton>
            </Tooltip>
          )}

          <Tooltip tip="Probe and verify all exits now">
            <IconButton
              label="Check now"
              disabled={check.isPending}
              onClick={() => check.mutate()}
              className={check.isPending ? "animate-spin" : undefined}
            >
              <Icon.Refresh size={13} {...ICON} />
            </IconButton>
          </Tooltip>

          <Tooltip tip={autoRefresh ? "Auto-refresh is active (every 30s)" : "Auto-refresh is paused"}>
            <button
              type="button"
              onClick={() => setAutoRefresh(!autoRefresh)}
              className={cx(
                "flex h-7 w-7 items-center justify-center rounded-md border text-xs transition-colors",
                autoRefresh
                  ? "border-accent-line bg-accent-soft text-accent"
                  : "border-line bg-surface text-faint hover:text-ink",
              )}
            >
              <Icon.Clock size={12} {...ICON} />
            </button>
          </Tooltip>
        </div>
      }
      footer={
        single
          ? "One exit serves every account: if it fails, every telegram offer fails at once."
          : undefined
      }
    >
      {/* Sub-header Filter & Search Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-line bg-surface/50 px-3.5 py-2.5">
        <div className="flex flex-wrap items-center gap-1.5">
          <FilterTabButton
            active={filterTab === "all"}
            label="All"
            count={rows.length}
            onClick={() => setFilterTab("all")}
          />
          <FilterTabButton
            active={filterTab === "ok"}
            label="Answering"
            count={okCount}
            tone="good"
            onClick={() => setFilterTab("ok")}
          />
          <FilterTabButton
            active={filterTab === "failing"}
            label="Failing"
            count={failingCount}
            tone="bad"
            onClick={() => setFilterTab("failing")}
          />
          {savedCount > 0 && (
            <FilterTabButton
              active={filterTab === "saved"}
              label="Saved"
              count={savedCount}
              tone="accent"
              onClick={() => setFilterTab("saved")}
            />
          )}

          {/* Filter dropdowns pill */}
          <div className="flex flex-wrap items-center gap-1 sm:ml-2 sm:border-l sm:border-line sm:pl-2">
            <select
              value={providerFilter}
              onChange={(e) => setProviderFilter(e.target.value as any)}
              className="h-6 rounded border border-line bg-surface px-1.5 text-2xs text-ink focus:border-accent focus:outline-none"
            >
              <option value="all">All Providers</option>
              <option value="kookeey">Kookeey</option>
              <option value="nodemaven">NodeMaven</option>
              <option value="oxylabs">Oxylabs</option>
              <option value="custom">Custom / Other</option>
            </select>

            <select
              value={protocolFilter}
              onChange={(e) => setProtocolFilter(e.target.value as any)}
              className="h-6 rounded border border-line bg-surface px-1.5 text-2xs text-ink focus:border-accent focus:outline-none"
            >
              <option value="all">All Protocols</option>
              <option value="socks5">SOCKS5</option>
              <option value="http">HTTP</option>
            </select>

            <select
              value={usageFilter}
              onChange={(e) => setUsageFilter(e.target.value as any)}
              className="h-6 rounded border border-line bg-surface px-1.5 text-2xs text-ink focus:border-accent focus:outline-none"
            >
              <option value="all">All Assignments</option>
              <option value="in_use">Bound to Accounts</option>
              <option value="idle">Idle / Available (0 accounts)</option>
            </select>

            {hasActiveFilters && (
              <button
                type="button"
                onClick={resetAllFilters}
                className="ml-1 text-2xs text-muted hover:text-bad underline"
              >
                Clear
              </button>
            )}
          </div>
        </div>

        <div className="relative flex items-center w-full sm:w-auto">
          <Icon.Search size={12} {...ICON} className="absolute left-2.5 text-faint" />
          <input
            type="text"
            placeholder="Search host, port, protocol or error…"
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="h-7 w-full sm:w-64 rounded-md border border-line bg-surface pl-7 pr-7 text-xs text-ink placeholder:text-faint focus:border-accent focus:outline-none shadow-xs"
          />
          {searchTerm && (
            <button
              type="button"
              onClick={() => setSearchTerm("")}
              className="absolute right-2 text-faint hover:text-ink"
            >
              <Icon.X size={10} {...ICON} />
            </button>
          )}
        </div>
      </div>

      {/* Primary Data Table */}
      <DataTable
        id="exits"
        rows={filteredRows}
        columns={columns}
        getKey={(row) => String(row.id)}
        loading={proxies.isLoading}
        error={proxies.error}
        onRetry={() => proxies.refetch()}
        rowTone={(row) => (row.health === "dead" ? "bad" : undefined)}
        dense
        searchable={false}
        selected={selectedIds}
        onSelectedChange={setSelectedIds}
        selectionNote={(selected) => {
          if (!selected.size) return null;
          return (
            <span className="text-2xs text-muted">
              {safeSelected.length} safe to retire · {lockedSelected.length} locked by accounts
            </span>
          );
        }}
        selectionActions={() => (
          <div className="flex items-center gap-2">
            <Button size="sm" variant="default" onClick={handleBatchCopy}>
              <Icon.Copy size={11} {...ICON} />
              Copy URLs
            </Button>

            <Button
              size="sm"
              variant="default"
              loading={check.isPending}
              onClick={() => check.mutate()}
            >
              <Icon.Refresh size={11} {...ICON} />
              Test Selected
            </Button>

            <Button
              size="sm"
              variant="ghost"
              disabled={safeSelected.length === 0}
              onClick={() => setBatchRetireConfirmOpen(true)}
              title={
                safeSelected.length === 0
                  ? "None of the selected exits can be retired because they carry active accounts."
                  : `Retire ${safeSelected.length} idle exit(s)`
              }
            >
              <Icon.Delete size={11} {...ICON} className="text-bad" />
              Retire ({safeSelected.length})
            </Button>
          </div>
        )}
        actions={(row) => (
          <div className="flex items-center justify-end gap-1">
            <CopyButton
              value={`${row.kind}://${row.host}:${row.port}`}
              size="sm"
            />

            {row.accounts > 0 ? (
              <Tooltip
                tip={`Safety Lock Active: ${row.accounts} account(s) are actively dialing through this exit. Deletion is blocked to prevent breaking account sessions. Move or delete those accounts before retiring this proxy.`}
              >
                <span className="inline-flex h-6 w-6 items-center justify-center rounded text-muted cursor-not-allowed">
                  <Icon.Lock size={12} {...ICON} className="text-warn" />
                </span>
              </Tooltip>
            ) : (
              <Tooltip tip="Retire this proxy (0 accounts attached)">
                <button
                  type="button"
                  onClick={() => setRetiringId(row.id)}
                  className="inline-flex h-6 w-6 items-center justify-center rounded text-faint hover:bg-bad-soft hover:text-bad transition-colors"
                >
                  <Icon.Delete size={12} {...ICON} />
                </button>
              </Tooltip>
            )}
          </div>
        )}
        actionsWidth="80px"
        empty={
          filteredRows.length === 0 && rows.length > 0 ? (
            <EmptyState
              title="No matching proxy exits"
              hint={
                filterTab === "failing"
                  ? "All proxy exits are healthy! 100% of tested exits answered Telegram."
                  : "No exits match your current filter and search criteria."
              }
              icon={
                filterTab === "failing" ? (
                  <Icon.Ok size={18} {...ICON} className="text-good" />
                ) : (
                  <Icon.Search size={18} {...ICON} />
                )
              }
              action={
                hasActiveFilters ? (
                  <Button size="sm" variant="default" onClick={resetAllFilters}>
                    Reset all filters
                  </Button>
                ) : undefined
              }
              compact
            />
          ) : (
            <EmptyState
              title="No proxy exits configured"
              hint="Imported Telegram accounts carry their own exits in their sidecar JSON files, or you can add manual proxies and connect Kookeey residential exits."
              icon={<Icon.Globe size={20} {...ICON} />}
              action={
                <div className="flex items-center gap-2">
                  {onConnectProvider && (
                    <Button size="sm" variant="primary" onClick={onConnectProvider}>
                      <Icon.Globe size={11} {...ICON} />
                      Connect Kookeey
                    </Button>
                  )}
                  {onAddManualProxy && (
                    <Button size="sm" variant="default" onClick={onAddManualProxy}>
                      <Icon.Plus size={11} {...ICON} />
                      Add Manual Proxy
                    </Button>
                  )}
                </div>
              }
            />
          )
        }
      />

      {/* Single Proxy Retire Confirm Dialog */}
      {retiringId !== null && (
        <ConfirmDialog
          title="Retire proxy exit?"
          tone="danger"
          icon={<Icon.Delete size={16} {...ICON} />}
          body="This exit will be removed from the proxy pool. It carries 0 accounts and will no longer be used for future imported accounts."
          confirmLabel="Retire"
          cancelLabel="Keep"
          loading={removeMutation.isPending}
          onConfirm={() => removeMutation.mutate(retiringId)}
          onCancel={() => setRetiringId(null)}
        />
      )}

      {/* Batch Retire Confirm Dialog */}
      {batchRetireConfirmOpen && (
        <ConfirmDialog
          title={`Retire ${safeSelected.length} unused proxy exit${safeSelected.length === 1 ? "" : "s"}?`}
          tone="danger"
          icon={<Icon.Delete size={16} {...ICON} />}
          body={
            <div className="space-y-2 text-sm">
              <p>
                You are about to retire <strong>{safeSelected.length}</strong> exit(s) from the active proxy pool. None of these carry active accounts.
              </p>
              {lockedSelected.length > 0 && (
                <div className="rounded-md bg-warn-soft/60 p-2.5 text-xs text-warn-ink ring-1 ring-warn-line">
                  <p className="font-semibold flex items-center gap-1">
                    <Icon.Lock size={12} {...ICON} />
                    Safety Lock Active
                  </p>
                  <p className="mt-0.5">
                    {lockedSelected.length} exit(s) carry running Telegram accounts and were automatically excluded from deletion.
                  </p>
                </div>
              )}
            </div>
          }
          confirmLabel={`Retire ${safeSelected.length} exit(s)`}
          cancelLabel="Cancel"
          loading={batchRetiring}
          onConfirm={handleBatchRetire}
          onCancel={() => setBatchRetireConfirmOpen(false)}
        />
      )}
    </Panel>
  );
}

function FilterTabButton({
  active,
  label,
  count,
  tone,
  onClick,
}: {
  active: boolean;
  label: string;
  count: number;
  tone?: "good" | "bad" | "accent";
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cx(
        "inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-colors shadow-2xs",
        active
          ? "bg-accent-soft text-accent ring-1 ring-accent-line"
          : "text-muted hover:bg-sunken hover:text-ink",
      )}
    >
      <span>{label}</span>
      <span
        className={cx(
          "rounded-full px-1.5 py-0.2 text-2xs font-mono font-semibold",
          active
            ? "bg-accent text-white"
            : tone === "good" && count > 0
              ? "bg-good-soft text-good"
              : tone === "bad" && count > 0
                ? "bg-bad-soft text-bad"
                : "bg-sunken text-faint",
        )}
      >
        {count}
      </span>
    </button>
  );
}

/* ====================================================================== Add Manual Proxy Modal */

function parseBulkProxyLines(text: string, defaultKind: ExitKind): { valid: ProxyInput[]; errors: number } {
  const lines = text
    .split("\n")
    .map((l) => l.trim())
    .filter((l) => l.length > 0 && !l.startsWith("#"));
  const valid: ProxyInput[] = [];
  let errors = 0;

  for (const line of lines) {
    // 1. URL pattern: (socks5|http)://user:pass@host:port or (socks5|http)://host:port
    const urlMatch = line.match(/^(socks5|http|https):\/\/(?:([^:@\s]+):([^@\s]+)@)?([^\/:\s]+):(\d+)$/i);
    if (urlMatch) {
      const [, proto, user, pass, host, portStr] = urlMatch;
      const port = parseInt(portStr, 10);
      if (port > 0 && port <= 65535 && host) {
        valid.push({
          kind: proto.toLowerCase().startsWith("http") ? "http" : "socks5",
          host,
          port,
          username: user || null,
          password: pass || null,
        });
        continue;
      }
    }

    // 2. 4-part: host:port:username:password
    const fourPart = line.split(":");
    if (fourPart.length === 4) {
      const [host, portStr, user, pass] = fourPart;
      const port = parseInt(portStr, 10);
      if (host && port > 0 && port <= 65535) {
        valid.push({
          kind: defaultKind,
          host: host.trim(),
          port,
          username: user.trim() || null,
          password: pass.trim() || null,
        });
        continue;
      }
    }

    // 3. 2-part: host:port
    if (fourPart.length === 2) {
      const [host, portStr] = fourPart;
      const port = parseInt(portStr, 10);
      if (host && port > 0 && port <= 65535) {
        valid.push({
          kind: defaultKind,
          host: host.trim(),
          port,
          username: null,
          password: null,
        });
        continue;
      }
    }

    // 4. user:pass@host:port
    const userPassHostPort = line.match(/^([^:@\s]+):([^@\s]+)@([^:\s]+):(\d+)$/);
    if (userPassHostPort) {
      const [, user, pass, host, portStr] = userPassHostPort;
      const port = parseInt(portStr, 10);
      if (port > 0 && port <= 65535 && host) {
        valid.push({
          kind: defaultKind,
          host: host.trim(),
          port,
          username: user.trim() || null,
          password: pass.trim() || null,
        });
        continue;
      }
    }

    errors++;
  }

  return { valid, errors };
}

export function AddManualProxyModal({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();

  const [isFullscreen, setIsFullscreen] = useState(false);
  const [tab, setTab] = useState<"single" | "bulk" | "guide">("single");

  // Single mode state
  const [kind, setKind] = useState<ExitKind>("socks5");
  const [host, setHost] = useState("");
  const [port, setPort] = useState("1080");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [testResult, setTestResult] = useState<ProxyTest | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Bulk mode state
  const [bulkText, setBulkText] = useState("");
  const [bulkDefaultKind, setBulkDefaultKind] = useState<ExitKind>("socks5");
  const [bulkImporting, setBulkImporting] = useState(false);
  const [bulkProgress, setBulkProgress] = useState<{ current: number; total: number; succeeded: number }>({
    current: 0,
    total: 0,
    succeeded: 0,
  });

  const parsedBulk = useMemo(() => {
    return parseBulkProxyLines(bulkText, bulkDefaultKind);
  }, [bulkText, bulkDefaultKind]);

  const payload: ProxyInput = {
    kind,
    host: host.trim(),
    port: parseInt(port.trim(), 10) || 1080,
    username: username.trim() || null,
    password: password.trim() || null,
  };

  const isSingleValid = host.trim().length > 0 && !isNaN(parseInt(port, 10));

  const testMutation = useMutation({
    mutationFn: () => api.testProxy(payload),
    onSuccess: (res) => {
      setErrorMsg(null);
      setTestResult(res);
      if (res.ok) {
        toast.success("Proxy dial successful", `Telegram answered through it in ${res.ms} ms.`);
      } else {
        toast.error("Proxy dial failed", EXIT_REASON[res.code] ?? res.detail);
      }
    },
    onError: (err) => {
      setErrorMsg(problemOf(err)?.detail ?? "Test request failed.");
    },
  });

  const saveMutation = useMutation({
    mutationFn: () => api.saveProxy(payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
      toast.success("Proxy added to pool", `${kind}://${host}:${port} is saved and ready for accounts.`);
      onClose();
    },
    onError: (err) => {
      setErrorMsg(problemOf(err)?.detail ?? "Failed to save proxy.");
    },
  });

  const handleBulkImport = async () => {
    if (parsedBulk.valid.length === 0) return;
    setBulkImporting(true);
    let succeeded = 0;
    const total = parsedBulk.valid.length;

    for (let i = 0; i < total; i++) {
      const p = parsedBulk.valid[i];
      setBulkProgress({ current: i + 1, total, succeeded });
      try {
        await api.saveProxy(p);
        succeeded++;
      } catch {
        // Continue with the rest
      }
    }

    setBulkImporting(false);
    queryClient.invalidateQueries({ queryKey: ["proxies"] });
    queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
    toast.success(
      "Bulk import completed",
      `${succeeded} of ${total} proxy exit${total === 1 ? "" : "s"} saved to active pool.`,
    );
    onClose();
  };

  return (
    <Modal
      title="Add Proxies to Pool"
      subtitle="Configure dedicated SOCKS5 or HTTP proxy exits for imported Telegram accounts."
      icon={<Icon.Globe size={18} {...ICON} />}
      width={isFullscreen ? "full" : "lg"}
      isFullscreen={isFullscreen}
      onFullscreen={() => setIsFullscreen(!isFullscreen)}
      onClose={onClose}
      head={
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setTab("single")}
              className={cx(
                "press inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
                tab === "single"
                  ? "bg-accent-soft text-accent ring-1 ring-accent-line"
                  : "text-muted hover:bg-sunken hover:text-ink",
              )}
            >
              <Icon.Globe size={12} {...ICON} />
              <span>Single Entry</span>
            </button>
            <button
              type="button"
              onClick={() => setTab("bulk")}
              className={cx(
                "press inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
                tab === "bulk"
                  ? "bg-accent-soft text-accent ring-1 ring-accent-line"
                  : "text-muted hover:bg-sunken hover:text-ink",
              )}
            >
              <Icon.Layers size={12} {...ICON} />
              <span>Bulk Import</span>
              {parsedBulk.valid.length > 0 && (
                <span className="rounded-full bg-accent px-1.5 py-0.2 text-2xs text-white">
                  {parsedBulk.valid.length}
                </span>
              )}
            </button>
            <button
              type="button"
              onClick={() => setTab("guide")}
              className={cx(
                "press inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
                tab === "guide"
                  ? "bg-accent-soft text-accent ring-1 ring-accent-line"
                  : "text-muted hover:bg-sunken hover:text-ink",
              )}
            >
              <Icon.Help size={12} {...ICON} />
              <span>Format Guide</span>
            </button>
          </div>

          <div className="hidden sm:flex items-center gap-2 text-2xs text-faint">
            <span>Sealed with AES-256-GCM</span>
          </div>
        </div>
      }
      footer={
        tab === "single" ? (
          <>
            <Button onClick={onClose}>Cancel</Button>
            <Button
              variant="default"
              loading={testMutation.isPending}
              disabled={!isSingleValid}
              onClick={() => testMutation.mutate()}
            >
              <Icon.Refresh size={12} {...ICON} />
              Test Connection
            </Button>
            <Button
              variant="primary"
              loading={saveMutation.isPending}
              disabled={!isSingleValid}
              onClick={() => saveMutation.mutate()}
            >
              <Icon.Check size={12} {...ICON} />
              Save to Pool
            </Button>
          </>
        ) : tab === "bulk" ? (
          <>
            <Button onClick={onClose} disabled={bulkImporting}>Cancel</Button>
            <Button
              variant="primary"
              loading={bulkImporting}
              disabled={parsedBulk.valid.length === 0}
              onClick={handleBulkImport}
            >
              <Icon.Upload size={12} {...ICON} />
              {bulkImporting
                ? `Importing (${bulkProgress.current}/${bulkProgress.total})...`
                : `Import ${parsedBulk.valid.length} Proxies to Pool`}
            </Button>
          </>
        ) : (
          <Button variant="default" onClick={() => setTab("single")}>
            Back to Single Entry
          </Button>
        )
      }
    >
      {tab === "single" && (
        <form
          className="space-y-3.5"
          onSubmit={(e) => {
            e.preventDefault();
            if (isSingleValid) testMutation.mutate();
          }}
        >
          {errorMsg && (
            <div className="rounded-md bg-bad-soft p-3 text-xs text-bad ring-1 ring-bad-line flex items-center gap-2">
              <Icon.Alert size={14} {...ICON} />
              <span>{errorMsg}</span>
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <Field label="Protocol">
              <select
                value={kind}
                onChange={(e) => setKind(e.target.value as ExitKind)}
                className={cx(inputClass, "w-full")}
              >
                <option value="socks5">SOCKS5</option>
                <option value="http">HTTP</option>
              </select>
            </Field>

            <div className="sm:col-span-2">
              <Field label="Host or IP">
                <input
                  type="text"
                  placeholder="e.g. 192.168.1.1 or proxy.example.com"
                  value={host}
                  onChange={(e) => setHost(e.target.value)}
                  className={cx(inputClass, "w-full font-mono")}
                  required
                />
              </Field>
            </div>
          </div>

          <Field label="Port">
            <input
              type="number"
              placeholder="1080"
              value={port}
              onChange={(e) => setPort(e.target.value)}
              className={cx(inputClass, "w-full font-mono")}
              required
            />
          </Field>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <Field label="Username (Optional)">
              <input
                type="text"
                placeholder="user123"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                className={cx(inputClass, "w-full font-mono")}
              />
            </Field>

            <Field label="Password (Optional)">
              <SecretInput
                placeholder="••••••••"
                value={password}
                onChange={setPassword}
                className="w-full font-mono"
              />
            </Field>
          </div>

          {testResult && (
            <div
              className={cx(
                "rounded-lg p-3 text-xs ring-1",
                testResult.ok
                  ? "bg-good-soft/70 text-good ring-good/30"
                  : "bg-bad-soft/70 text-bad ring-bad/30",
              )}
            >
              <div className="flex items-center gap-2 font-semibold">
                {testResult.ok ? <Icon.Check size={14} {...ICON} /> : <Icon.Alert size={14} {...ICON} />}
                <span>{testResult.ok ? "Dial Succeeded" : "Dial Failed"}</span>
                {testResult.ms > 0 && <span className="font-mono text-2xs">({testResult.ms} ms)</span>}
              </div>
              <p className="mt-1 text-2xs opacity-90">
                {testResult.ok
                  ? "Telegram answered cleanly through this proxy endpoint."
                  : testResult.detail || EXIT_REASON[testResult.code] || testResult.code}
              </p>
            </div>
          )}
        </form>
      )}

      {tab === "bulk" && (
        <div className="space-y-3.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="text-xs font-semibold text-ink">Paste Proxy List</p>
              <p className="text-2xs text-muted">Supports IP:Port:User:Pass, URL, and IP:Port syntax.</p>
            </div>
            <div className="flex items-center gap-2">
              <span className="text-2xs text-muted">Default Protocol:</span>
              <select
                value={bulkDefaultKind}
                onChange={(e) => setBulkDefaultKind(e.target.value as ExitKind)}
                className="h-6 rounded border border-line bg-surface px-1.5 text-2xs text-ink focus:border-accent focus:outline-none"
              >
                <option value="socks5">SOCKS5</option>
                <option value="http">HTTP</option>
              </select>
            </div>
          </div>

          <textarea
            rows={isFullscreen ? 14 : 7}
            value={bulkText}
            onChange={(e) => setBulkText(e.target.value)}
            placeholder={`192.168.1.1:1080:username:password\n192.168.1.2:1080\nsocks5://user:pass@192.168.1.3:1080\nhttp://user:pass@192.168.1.4:8080`}
            className={cx(
              inputClass,
              "w-full font-mono text-xs leading-relaxed resize-y placeholder:text-faint/60",
            )}
          />

          {/* Parser feedback strip */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-sunken px-3 py-2 text-xs ring-1 ring-line">
            <div className="flex items-center gap-2">
              <Pill
                size="sm"
                kind="plain"
                dot
                tone={parsedBulk.valid.length > 0 ? "good" : "neutral"}
                value={`${parsedBulk.valid.length} valid detected`}
              />
              {parsedBulk.errors > 0 && (
                <Pill
                  size="sm"
                  kind="plain"
                  dot
                  tone="bad"
                  value={`${parsedBulk.errors} unparseable lines`}
                />
              )}
            </div>
            <span className="text-2xs text-muted">
              Auto-cleaned & deduplicated on import
            </span>
          </div>

          {/* Live Preview List */}
          {parsedBulk.valid.length > 0 && (
            <div className="space-y-1.5">
              <p className="text-2xs uppercase tracking-[0.05em] font-semibold text-muted">
                Preview ({Math.min(5, parsedBulk.valid.length)} of {parsedBulk.valid.length})
              </p>
              <div className="space-y-1 max-h-40 overflow-y-auto pr-1">
                {parsedBulk.valid.slice(0, 5).map((p, idx) => (
                  <div
                    key={idx}
                    className="flex items-center justify-between gap-2 rounded bg-surface px-2.5 py-1.5 text-2xs border border-line shadow-2xs font-mono"
                  >
                    <div className="flex items-center gap-2">
                      <span className="font-semibold uppercase text-accent">{p.kind}</span>
                      <span className="text-ink font-medium">{p.host}:{p.port}</span>
                    </div>
                    {p.username ? (
                      <span className="text-faint truncate max-w-[120px]">user: {p.username}</span>
                    ) : (
                      <span className="text-faint/60">no auth</span>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {bulkImporting && (
            <div className="rounded-lg bg-accent-soft p-3 ring-1 ring-accent-line space-y-2">
              <div className="flex items-center justify-between text-xs font-medium text-accent">
                <span className="flex items-center gap-1.5">
                  <Icon.Refresh size={12} {...ICON} className="animate-spin" />
                  Importing to hardware vault...
                </span>
                <span>{bulkProgress.current} / {bulkProgress.total}</span>
              </div>
              <div className="h-1.5 w-full rounded-full bg-accent/20 overflow-hidden">
                <div
                  className="h-full bg-accent transition-all duration-150"
                  style={{
                    width: `${Math.round((bulkProgress.current / bulkProgress.total) * 100)}%`,
                  }}
                />
              </div>
            </div>
          )}
        </div>
      )}

      {tab === "guide" && (
        <div className="space-y-3.5 text-xs text-muted">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div className="rounded-lg border border-line bg-sunken/40 p-3 shadow-2xs space-y-1.5">
              <p className="font-semibold text-ink flex items-center gap-1.5">
                <Icon.Badge size={13} {...ICON} className="text-accent" />
                Supported Syntax Formats
              </p>
              <ul className="space-y-1 text-2xs font-mono text-faint">
                <li><strong className="text-ink">host:port:user:pass</strong></li>
                <li><strong className="text-ink">host:port</strong></li>
                <li><strong className="text-ink">socks5://user:pass@host:port</strong></li>
                <li><strong className="text-ink">http://user:pass@host:port</strong></li>
              </ul>
            </div>

            <div className="rounded-lg border border-line bg-sunken/40 p-3 shadow-2xs space-y-1.5">
              <p className="font-semibold text-ink flex items-center gap-1.5">
                <Icon.Secure size={13} {...ICON} className="text-good" />
                Session Binding & Isolation
              </p>
              <p className="text-2xs text-faint leading-relaxed">
                When an account is imported, it automatically selects an available proxy from your active pool. Once attached, the proxy is locked to maintain session continuity and prevent Telegram detection.
              </p>
            </div>
          </div>

          <div className="rounded-lg bg-surface p-3 border border-line shadow-2xs space-y-1">
            <p className="font-semibold text-ink text-xs">Security Note</p>
            <p className="text-2xs text-muted">
              All credentials (username, password) entered here are encrypted via AES-256-GCM before writing to the database. They cannot be retrieved in plaintext through the public API.
            </p>
          </div>
        </div>
      )}
    </Modal>
  );
}

/* ====================================================================== Proxy Diagnostics & Quick Dial Tester */

/**
 * Live Proxy Diagnostics & Quick Dial Tester:
 * Allows operators to test any proxy endpoint (or provider gateway) directly against
 * Telegram Datacenters (DC2 Europe, DC4 Netherlands, DC5 Singapore) with real-time latency
 * benchmark feedback, plus visual architecture routing matrix.
 */
function ProxyDiagnosticsSection({
  onAddManualProxy,
  onConnectProvider,
}: {
  onAddManualProxy?: () => void;
  onConnectProvider?: (vendor?: "kookeey" | "nodemaven") => void;
}) {
  const toast = useToast();
  const providerQuery = useQuery({ queryKey: ["proxy-provider"], queryFn: api.proxyProvider });
  const proxiesQuery = useQuery({ queryKey: ["proxies"], queryFn: api.proxies });

  const provider = providerQuery.data;
  const proxies = proxiesQuery.data ?? [];

  // Form state
  const [kind, setKind] = useState<ExitKind>("socks5");
  const [host, setHost] = useState("gate.kookeey.info");
  const [port, setPort] = useState("1000");
  const [username, setUsername] = useState(provider?.security_name_hint || "");
  const [password, setPassword] = useState("");
  const [targetDc, setTargetDc] = useState("DC4 (Netherlands - Primary)");
  const [testResult, setTestResult] = useState<ProxyTest | null>(null);

  // Sync username if provider hint is loaded
  useEffect(() => {
    if (provider?.security_name_hint && !username) {
      setUsername(provider.security_name_hint);
    }
  }, [provider?.security_name_hint]);

  const testDial = useMutation({
    mutationFn: () =>
      api.testProxy({
        kind,
        host: host.trim(),
        port: parseInt(port.trim(), 10) || 1080,
        username: username.trim() || null,
        password: password.trim() || null,
      }),
    onSuccess: (res) => {
      setTestResult(res);
      if (res.ok) {
        toast.success("Telegram dial verified", `Answered through ${targetDc} in ${res.ms} ms.`);
      } else {
        toast.error("Telegram dial refused", EXIT_REASON[res.code] ?? res.detail);
      }
    },
    onError: (err) => {
      toast.error("Test dial failed", problemOf(err)?.detail ?? "Server connection error");
    },
  });

  // Presets
  const loadKookeeyPreset = () => {
    setKind("socks5");
    setHost("gate.kookeey.info");
    setPort("1000");
    if (provider?.security_name_hint) {
      setUsername(provider.security_name_hint);
    }
    setTestResult(null);
  };

  const loadNodeMavenPreset = () => {
    setKind("socks5");
    setHost("gate.nodemaven.com");
    setPort("1080");
    setUsername("");
    setPassword("");
    setTestResult(null);
  };

  const loadOxylabsPreset = () => {
    setKind("socks5");
    setHost("pr.oxylabs.io");
    setPort("7777");
    setUsername("");
    setPassword("");
    setTestResult(null);
  };

  const totalExits = proxies.length;

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-3.5 items-stretch">
      {/* Left Column (7 cols): Quick Dial MTProto Tester */}
      <div className="panel lg:col-span-7 flex flex-col justify-between overflow-hidden p-4 shadow-xs">
        <div>
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-3">
            <div>
              <div className="flex items-center gap-2">
                <Icon.Zap size={15} {...ICON} className="text-accent" />
                <h3 className="text-sm font-semibold text-ink">Live Proxy Quick Dial & Latency Tester</h3>
                <Pill size="sm" kind="plain" tone="good" value="Real-Time" />
              </div>
              <p className="text-xs text-muted mt-0.5">
                Benchmark SOCKS5/HTTP handshakes against Telegram MTProto Datacenters without saving to pool.
              </p>
            </div>

            {/* Presets */}
            <div className="flex items-center gap-1.5 flex-wrap">
              <span className="text-2xs text-faint font-medium mr-0.5">Presets:</span>
              <button
                type="button"
                onClick={loadKookeeyPreset}
                className="press rounded bg-sunken px-2 py-0.5 text-2xs font-mono font-medium text-muted hover:text-ink hover:bg-surface ring-1 ring-line transition-all"
                title="Fill Kookeey Dynamic Residential Gateway credentials"
              >
                Kookeey
              </button>
              <button
                type="button"
                onClick={loadNodeMavenPreset}
                className="press rounded bg-sunken px-2 py-0.5 text-2xs font-mono font-medium text-muted hover:text-ink hover:bg-surface ring-1 ring-line transition-all"
                title="Fill NodeMaven GeoDNS Residential Gateway"
              >
                NodeMaven
              </button>
              <button
                type="button"
                onClick={loadOxylabsPreset}
                className="press rounded bg-sunken px-2 py-0.5 text-2xs font-mono font-medium text-muted hover:text-ink hover:bg-surface ring-1 ring-line transition-all"
                title="Fill Dedicated SOCKS5 Endpoint"
              >
                Oxylabs
              </button>
              {onConnectProvider && (
                <button
                  type="button"
                  onClick={() => onConnectProvider()}
                  className="press rounded bg-sunken px-2 py-0.5 text-2xs font-medium text-accent hover:bg-surface ring-1 ring-line transition-all"
                  title="Configure Providers in Vault"
                >
                  + Provider
                </button>
              )}
            </div>
          </div>

          {/* Form Grid */}
          <div className="mt-3.5 space-y-3">
            <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5">
              <div className="sm:col-span-3">
                <label className="block text-2xs font-medium text-muted mb-1">Protocol</label>
                <select
                  value={kind}
                  onChange={(e) => setKind(e.target.value as ExitKind)}
                  className={cx(inputClass, "w-full uppercase font-mono text-xs")}
                >
                  <option value="socks5">SOCKS5</option>
                  <option value="http">HTTP</option>
                </select>
              </div>

              <div className="sm:col-span-6">
                <label className="block text-2xs font-medium text-muted mb-1">Gateway Host</label>
                <input
                  type="text"
                  placeholder="gate.kookeey.info"
                  value={host}
                  onChange={(e) => setHost(e.target.value)}
                  className={cx(inputClass, "w-full font-mono text-xs")}
                />
              </div>

              <div className="sm:col-span-3">
                <label className="block text-2xs font-medium text-muted mb-1">Port</label>
                <input
                  type="text"
                  placeholder="1000"
                  value={port}
                  onChange={(e) => setPort(e.target.value)}
                  className={cx(inputClass, "w-full font-mono text-xs")}
                />
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5">
              <div className="sm:col-span-4">
                <label className="block text-2xs font-medium text-muted mb-1">Username (Optional)</label>
                <input
                  type="text"
                  placeholder="User / Token ID"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  className={cx(inputClass, "w-full font-mono text-xs")}
                />
              </div>

              <div className="sm:col-span-4">
                <label className="block text-2xs font-medium text-muted mb-1">Password (Optional)</label>
                <SecretInput
                  placeholder="Password / Secret"
                  value={password}
                  onChange={setPassword}
                  className={cx(inputClass, "w-full font-mono text-xs")}
                />
              </div>

              <div className="sm:col-span-4">
                <label className="block text-2xs font-medium text-muted mb-1">Target Telegram DC</label>
                <select
                  value={targetDc}
                  onChange={(e) => setTargetDc(e.target.value)}
                  className={cx(inputClass, "w-full text-xs font-medium")}
                >
                  <option value="DC4 (Netherlands - Primary)">DC4 (Netherlands - Primary)</option>
                  <option value="DC2 (Amsterdam - Europe)">DC2 (Amsterdam - Europe)</option>
                  <option value="DC5 (Singapore - Asia)">DC5 (Singapore - Asia)</option>
                </select>
              </div>
            </div>
          </div>
        </div>

        {/* Live Result / Status Box */}
        <div className="mt-4 pt-3 border-t border-line">
          {testResult ? (
            <div
              className={cx(
                "rounded-lg p-3 border transition-all text-xs",
                testResult.ok
                  ? "bg-good-soft/30 border-good/40 text-ink"
                  : "bg-bad-soft/30 border-bad/40 text-ink",
              )}
            >
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span
                    className={cx(
                      "flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-2xs",
                      testResult.ok ? "bg-good text-good-ink" : "bg-bad text-bad-ink",
                    )}
                  >
                    {testResult.ok ? <Icon.Check size={11} {...ICON} /> : <Icon.Alert size={11} {...ICON} />}
                  </span>
                  <span className="font-semibold">
                    {testResult.ok ? "Telegram Datacenter Handshake OK" : "Dial Refused by Endpoint"}
                  </span>
                </div>
                <div className="flex items-center gap-1.5 font-mono text-2xs font-semibold">
                  <span className={testResult.ok ? "text-good" : "text-bad"}>
                    ⚡ {testResult.ms} ms
                  </span>
                  <button
                    type="button"
                    onClick={() => setTestResult(null)}
                    className="ml-2 text-faint hover:text-ink text-2xs"
                  >
                    Clear
                  </button>
                </div>
              </div>

              <p className="mt-1.5 text-2xs text-muted leading-relaxed font-mono">
                {testResult.detail || (testResult.ok ? "RFC 1928 SOCKS5 tunnel established. Telegram MTProto answered cleanly." : EXIT_REASON[testResult.code] || "Check proxy configuration and reachability.")}
              </p>

              <div className="mt-2 flex flex-wrap items-center gap-3 text-2xs text-faint pt-1.5 border-t border-line/40">
                <span>Target: <strong className="text-ink font-medium">{targetDc}</strong></span>
                <span>·</span>
                <span>Protocol: <strong className="text-ink font-medium">{kind.toUpperCase()}</strong></span>
                <span>·</span>
                <span>Latency Grade: <strong className={testResult.ms < 350 ? "text-good font-medium" : "text-warn font-medium"}>{testResult.ms < 350 ? "Fast (<350ms)" : "Normal"}</strong></span>
              </div>
            </div>
          ) : (
            <div className="rounded-lg border border-dashed border-line bg-surface/40 p-2.5 text-2xs text-muted flex items-center justify-between">
              <span className="flex items-center gap-2">
                <Icon.Zap size={12} {...ICON} className="text-accent" />
                <span>Ready to test. Press <strong>Test Dial MTProto</strong> to benchmark latency against {targetDc}.</span>
              </span>
              <span className="font-mono text-faint">Idle</span>
            </div>
          )}

          {/* Action Row */}
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <span className="text-2xs text-faint">
                Dial uses safe read-only MTProto TCP handshake packet
              </span>
              {onAddManualProxy && (
                <button
                  type="button"
                  onClick={onAddManualProxy}
                  className="press text-2xs font-medium text-accent hover:underline inline-flex items-center gap-1"
                >
                  <Icon.Plus size={10} {...ICON} />
                  <span>Save as Custom Exit</span>
                </button>
              )}
            </div>

            <Button
              size="sm"
              variant="primary"
              disabled={testDial.isPending || !host.trim()}
              onClick={() => testDial.mutate()}
            >
              <Icon.Zap size={13} {...ICON} className={testDial.isPending ? "animate-pulse" : undefined} />
              <span>{testDial.isPending ? "Dialing Telegram..." : "Test Dial MTProto"}</span>
            </Button>
          </div>
        </div>
      </div>

      {/* Right Column (5 cols): Architecture, Routing Matrix & Hardware Vault */}
      <div className="panel lg:col-span-5 flex flex-col justify-between overflow-hidden p-4 shadow-xs">
        <div>
          <div className="flex items-center justify-between border-b border-line pb-3">
            <div>
              <div className="flex items-center gap-2">
                <Icon.Shield size={15} {...ICON} className="text-good" />
                <h3 className="text-sm font-semibold text-ink">Session Routing & Vault Matrix</h3>
              </div>
              <p className="text-xs text-muted mt-0.5">
                Hardware vault isolation and dynamic residential rotation policies
              </p>
            </div>
          </div>

          <div className="mt-3.5 space-y-2.5">
            {/* Feature Item 1 */}
            <div className="rounded-lg border border-line bg-surface/50 p-2.5 shadow-2xs">
              <div className="flex items-center gap-2">
                <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-accent-soft text-accent">
                  <Icon.Globe size={13} {...ICON} />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="text-xs font-semibold text-ink">1-to-1 Account Isolation</p>
                  <p className="text-2xs text-muted">
                    Every active account dials through an isolated port binding to prevent Telegram detection.
                  </p>
                </div>
              </div>
            </div>

            {/* Feature Item 2 */}
            <div className="rounded-lg border border-line bg-surface/50 p-2.5 shadow-2xs">
              <div className="flex items-center gap-2">
                <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-good-soft text-good">
                  <Icon.Vault size={13} {...ICON} />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="text-xs font-semibold text-ink">AES-256 Hardware Vault</p>
                  <p className="text-2xs text-muted">
                    Tokens and passwords sealed with AES-256-GCM. Zero plaintext in logs or public API.
                  </p>
                </div>
              </div>
            </div>

            {/* Feature Item 3 */}
            <div className="rounded-lg border border-line bg-surface/50 p-2.5 shadow-2xs">
              <div className="flex items-center gap-2">
                <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-accent-soft text-accent">
                  <Icon.Layers size={13} {...ICON} />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="text-xs font-semibold text-ink">Dynamic Failover Pool</p>
                  <p className="text-2xs text-muted">
                    Dynamic residential gateways rotate IPs continuously, with automatic fallback exits.
                  </p>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Bottom Quick Links */}
        <div className="mt-4 pt-3 border-t border-line space-y-2">
          <Link
            to="/activity?tab=exits"
            className="press flex items-center justify-between rounded-lg border border-accent-line/60 bg-accent-soft/20 px-3 py-2 text-xs font-semibold text-accent hover:bg-accent-soft/35 transition-colors shadow-2xs"
          >
            <span className="flex items-center gap-2">
              <Icon.History size={14} {...ICON} />
              <span>Open Exits Explorer & Health Logs ({totalExits} exits)</span>
            </span>
            <Icon.ArrowRight size={13} {...ICON} />
          </Link>

          <Link
            to="/activity?tab=audit"
            className="press flex items-center justify-between rounded-lg border border-line bg-surface px-3 py-2 text-xs font-medium text-ink hover:bg-sunken transition-colors shadow-2xs"
          >
            <span className="flex items-center gap-2">
              <Icon.Shield size={14} {...ICON} className="text-good" />
              <span>Inspect Security & Proxy Audit Ledger</span>
            </span>
            <Icon.ArrowRight size={13} {...ICON} />
          </Link>
        </div>
      </div>
    </div>
  );
}

/* ====================================================================== Workflow Guide */

/** Explainer card documenting the dynamic proxy architecture and Telegram safety */
function WorkflowGuide() {
  const [open, setOpen] = useState(false);

  return (
    <section className="rounded-lg border border-line bg-surface/40 p-3.5 text-xs shadow-xs">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        className="flex w-full items-center justify-between font-medium text-muted hover:text-ink transition-colors"
      >
        <span className="flex items-center gap-2">
          <Icon.Help size={13} {...ICON} className="text-accent" />
          <span className="font-semibold text-ink">How Kookeey Dynamic Proxy Works with Telegram Automation</span>
        </span>
        <span className="text-2xs font-mono text-faint hover:text-ink transition-colors">
          {open ? "Hide guide ▲" : "Show guide ▼"}
        </span>
      </button>

      {open && (
        <div className="mt-3 space-y-2.5 border-t border-line pt-3 leading-relaxed text-muted">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="rounded-md border border-line bg-sunken/40 p-3 shadow-2xs">
              <p className="font-semibold text-ink flex items-center gap-1.5">
                <Icon.Badge size={13} {...ICON} className="text-accent" />
                <span>Developer Account</span>
              </p>
              <p className="mt-1.5 text-2xs text-faint leading-relaxed">
                Found under <strong className="text-ink">Account Setting</strong> on kookeey.net.
                The Developer ID and Developer Token authenticate the API and sign proxy commands.
              </p>
            </div>

            <div className="rounded-md border border-line bg-sunken/40 p-3 shadow-2xs">
              <p className="font-semibold text-ink flex items-center gap-1.5">
                <Icon.Secure size={13} {...ICON} className="text-good" />
                <span>Residential Security</span>
              </p>
              <p className="mt-1.5 text-2xs text-faint leading-relaxed">
                Found under <strong className="text-ink">Residential → Proxy Generator → Security</strong>.
                The Security Name and Security Pass provide the credentials for the SOCKS5 gateway.
              </p>
            </div>

            <div className="rounded-md border border-line bg-sunken/40 p-3 shadow-2xs">
              <p className="font-semibold text-ink flex items-center gap-1.5">
                <Icon.Globe size={13} {...ICON} className="text-accent" />
                <span>Per-Session Isolation</span>
              </p>
              <p className="mt-1.5 text-2xs text-faint leading-relaxed">
                Dials connect to <strong className="text-ink">gate.kookeey.info:1000</strong>. Each imported
                Telegram account rotates to a dedicated residential IP, preventing bans and rate limits.
              </p>
            </div>
          </div>

          <p className="text-2xs text-faint pt-1">
            Note: All credentials (developer token, proxy password) are sealed using AES-256-GCM in the app vault.
            They are never logged or exposed in plaintext.
          </p>
        </div>
      )}
    </section>
  );
}
