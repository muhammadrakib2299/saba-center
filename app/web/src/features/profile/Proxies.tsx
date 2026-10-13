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

import { useMemo, useState } from "react";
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
  EmptyState,
  Field,
  IconButton,
  Modal,
  Panel,
  Pill,
  RelativeTime,
  SecretInput,
  cx,
  inputClass,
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
}: {
  onConnectProvider: (vendor?: "kookeey" | "nodemaven") => void;
}) {
  const [addingManualProxy, setAddingManualProxy] = useState(false);

  return (
    <div className="flex flex-col gap-3.5">
      <MultiProviderSection onConnect={onConnectProvider} />
      <ExitsPanel
        onAddManualProxy={() => setAddingManualProxy(true)}
        onConnectProvider={() => onConnectProvider()}
      />
      <WorkflowGuide />

      {addingManualProxy && (
        <AddManualProxyModal onClose={() => setAddingManualProxy(false)} />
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
 * Houses both Kookeey and NodeMaven residential dynamic proxy integrations,
 * along with Oxylabs if present in the pool.
 */
function MultiProviderSection({
  onConnect,
}: {
  onConnect: (vendor?: "kookeey" | "nodemaven") => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const query = useQuery({ queryKey: ["proxy-provider"], queryFn: api.proxyProvider });
  const providerData = query.data;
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
      toast.error("Could not disconnect", problemOf(error)?.detail);
    },
  });

  const disconnectNodeMaven = useMutation({
    mutationFn: api.disconnectNodeMavenProvider,
    onSuccess: () => {
      setDisconnectingVendor(null);
      queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      toast.success("NodeMaven disconnected", "NodeMaven credentials removed from vault.");
    },
    onError: (error) => {
      setDisconnectingVendor(null);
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

  const kookeeyStatus = providerStatus(kookeey.connected, kookeey.source, kookeey.locked);
  const nodemavenStatus = providerStatus(nodemaven.connected, nodemaven.source, nodemaven.locked);

  const kookeeyPassRate =
    kookeey.exits.total > 0 ? Math.round((kookeey.exits.ok / kookeey.exits.total) * 100) : 0;
  const nodemavenPassRate =
    nodemaven.exits.total > 0 ? Math.round((nodemaven.exits.ok / nodemaven.exits.total) * 100) : 0;

  return (
    <div className="flex flex-col gap-3">
      {/* Top Section Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-1">
        <div>
          <h2 className="text-base font-semibold text-ink">Connected Proxy Providers</h2>
          <p className="text-xs text-muted">
            Residential dynamic credentials sealed in hardware vault. Telegram dials rotate through connected gateways.
          </p>
        </div>
        <Tooltip tip="Connect or add another proxy provider">
          <IconButton
            label="Add Proxy Provider"
            onClick={() => onConnect("nodemaven")}
            className="border border-line bg-surface hover:bg-surface-hover"
          >
            <Icon.Plus size={14} {...ICON} />
          </IconButton>
        </Tooltip>
      </div>

      {/* Grid of Provider Cards */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3.5">
        {/* Kookeey Provider Card */}
        <div className="panel flex flex-col overflow-hidden" data-tour="kookeey-provider">
          <div className="flex flex-col gap-3 p-4 flex-1">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-3">
                <div className="relative flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-accent-soft text-accent ring-1 ring-accent-line shadow-xs">
                  <Icon.Globe size={20} {...ICON} />
                  {kookeey.connected && (
                    <span className="absolute -bottom-0.5 -right-0.5 flex h-3 w-3 items-center justify-center rounded-full bg-surface ring-2 ring-surface">
                      <span className="h-1.5 w-1.5 rounded-full bg-good animate-pulse" />
                    </span>
                  )}
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-sm font-semibold text-ink">Kookeey Residential</h3>
                    <Pill size="sm" kind="plain" dot tone={kookeeyStatus.tone} value={kookeeyStatus.label} />
                  </div>
                  <p className="text-xs text-muted mt-0.5">
                    {kookeey.source === "app"
                      ? "Connected dynamically in app"
                      : kookeey.source === "env"
                        ? "Read from .env"
                        : "No credentials connected"}
                  </p>
                </div>
              </div>

              {/* Icon Action Buttons for Kookeey */}
              <div className="flex items-center gap-1.5">
                <Tooltip tip={kookeey.connected ? "Replace Credentials" : "Connect Kookeey"}>
                  <IconButton
                    label={kookeey.connected ? "Replace Credentials" : "Connect Kookeey"}
                    onClick={() => onConnect("kookeey")}
                  >
                    <Icon.Vault size={13} {...ICON} />
                  </IconButton>
                </Tooltip>
                <Tooltip tip="Check all Kookeey exits">
                  <IconButton
                    label="Check exits"
                    disabled={check.isPending}
                    onClick={() => check.mutate()}
                    className={check.isPending ? "animate-spin" : undefined}
                  >
                    <Icon.Refresh size={13} {...ICON} />
                  </IconButton>
                </Tooltip>
                {kookeey.source === "app" && (
                  <Tooltip tip="Disconnect Kookeey">
                    <IconButton
                      label="Disconnect"
                      onClick={() => setDisconnectingVendor("kookeey")}
                      className="text-bad hover:bg-bad-soft"
                    >
                      <Icon.Delete size={13} {...ICON} />
                    </IconButton>
                  </Tooltip>
                )}
              </div>
            </div>

            {/* Badges */}
            <div className="flex flex-wrap items-center gap-1.5 pt-1">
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

          {/* Figures Footer */}
          <div className="grid grid-cols-3 gap-px border-t border-line bg-line">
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
        </div>

        {/* NodeMaven Provider Card */}
        <div className="panel flex flex-col overflow-hidden" data-tour="nodemaven-provider">
          <div className="flex flex-col gap-3 p-4 flex-1">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-3">
                <div className="relative flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-accent-soft text-accent ring-1 ring-accent-line shadow-xs">
                  <Icon.Shield size={20} {...ICON} />
                  {nodemaven.connected && (
                    <span className="absolute -bottom-0.5 -right-0.5 flex h-3 w-3 items-center justify-center rounded-full bg-surface ring-2 ring-surface">
                      <span className="h-1.5 w-1.5 rounded-full bg-good animate-pulse" />
                    </span>
                  )}
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-sm font-semibold text-ink">NodeMaven Residential</h3>
                    <Pill size="sm" kind="plain" dot tone={nodemavenStatus.tone} value={nodemavenStatus.label} />
                  </div>
                  <p className="text-xs text-muted mt-0.5">
                    {nodemaven.connected ? "Connected dynamically in app" : "GeoDNS dynamic residential proxy"}
                  </p>
                </div>
              </div>

              {/* Icon Action Buttons for NodeMaven */}
              <div className="flex items-center gap-1.5">
                <Tooltip tip={nodemaven.connected ? "Replace Credentials" : "Connect NodeMaven"}>
                  <IconButton
                    label={nodemaven.connected ? "Replace Credentials" : "Connect NodeMaven"}
                    onClick={() => onConnect("nodemaven")}
                  >
                    <Icon.Vault size={13} {...ICON} />
                  </IconButton>
                </Tooltip>
                <Tooltip tip="Check all NodeMaven exits">
                  <IconButton
                    label="Check exits"
                    disabled={check.isPending}
                    onClick={() => check.mutate()}
                    className={check.isPending ? "animate-spin" : undefined}
                  >
                    <Icon.Refresh size={13} {...ICON} />
                  </IconButton>
                </Tooltip>
                {nodemaven.connected && (
                  <Tooltip tip="Disconnect NodeMaven">
                    <IconButton
                      label="Disconnect"
                      onClick={() => setDisconnectingVendor("nodemaven")}
                      className="text-bad hover:bg-bad-soft"
                    >
                      <Icon.Delete size={13} {...ICON} />
                    </IconButton>
                  </Tooltip>
                )}
              </div>
            </div>

            {/* Badges */}
            <div className="flex flex-wrap items-center gap-1.5 pt-1">
              {nodemaven.api_key_hint ? (
                <IdentityBadge
                  icon={<Icon.Badge size={11} {...ICON} />}
                  label="API Key"
                  value={nodemaven.api_key_hint}
                  hint="Sealed"
                />
              ) : (
                <span className="text-2xs text-faint">No API Key configured</span>
              )}
              {nodemaven.proxy_username_hint && (
                <IdentityBadge
                  icon={<Icon.Secure size={11} {...ICON} />}
                  label="Proxy User"
                  value={nodemaven.proxy_username_hint}
                />
              )}
              <IdentityBadge
                icon={<Icon.Globe size={11} {...ICON} />}
                label="Gateway"
                value={nodemaven.gateway || "gate.nodemaven.com:1080"}
              />
            </div>
          </div>

          {/* Figures Footer */}
          <div className="grid grid-cols-3 gap-px border-t border-line bg-line">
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
        </div>
      </div>

      <WorkflowPipeline
        provider={providerData}
        exits={{
          total: kookeey.exits.total + nodemaven.exits.total,
          ok: kookeey.exits.ok + nodemaven.exits.ok,
        }}
      />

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
      icon: <Icon.Badge size={12} {...ICON} />,
    },
    {
      num: "2",
      title: "Residential Security",
      detail: provider?.security_name_hint ? `User: ${provider.security_name_hint}` : "Proxy Username",
      token: provider?.connected ? "Pass Sealed" : "Pass Required",
      active: Boolean(provider?.connected),
      icon: <Icon.Secure size={12} {...ICON} />,
    },
    {
      num: "3",
      title: "SOCKS5 Gateway",
      detail: provider?.gateway ?? "gate.kookeey.info:1000",
      token: "Dynamic Pool",
      active: Boolean(provider?.connected),
      icon: <Icon.Globe size={12} {...ICON} />,
    },
    {
      num: "4",
      title: "Telegram Multi-Dial",
      detail: `${exits.ok} of ${exits.total} exits live`,
      token: exits.ok > 0 ? "DC Reached" : "Pending",
      active: exits.ok > 0,
      icon: <Icon.Zap size={12} {...ICON} />,
    },
  ];

  return (
    <div className="grid grid-cols-1 gap-2 min-[480px]:grid-cols-2 lg:grid-cols-4">
      {steps.map((step, idx) => (
        <div
          key={step.num}
          className={cx(
            "relative flex items-center gap-2.5 rounded-lg border p-2.5 transition-colors shadow-xs",
            step.active
              ? "border-good/30 bg-good-soft/30 text-ink"
              : "border-line bg-surface/60 text-muted",
          )}
        >
          <span
            className={cx(
              "flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold",
              step.active
                ? "bg-good text-good-ink"
                : "bg-sunken text-muted ring-1 ring-line",
            )}
          >
            {step.active ? <Icon.Check size={12} {...ICON} /> : step.num}
          </span>
          <div className="min-w-0 flex-1">
            <p className="truncate text-xs font-semibold text-ink">{step.title}</p>
            <p className="truncate font-mono text-2xs text-muted">{step.detail}</p>
          </div>
          <span
            className={cx(
              "shrink-0 rounded px-1.5 py-0.5 text-2xs font-medium",
              step.active
                ? "bg-good/15 text-good"
                : "bg-sunken text-faint ring-1 ring-line",
            )}
          >
            {step.token}
          </span>
          {idx < steps.length - 1 && (
            <div className="hidden sm:block absolute -right-2 top-1/2 -translate-y-1/2 z-10 text-faint">
              <Icon.ArrowRight size={10} {...ICON} />
            </div>
          )}
        </div>
      ))}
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

function AddManualProxyModal({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();

  const [kind, setKind] = useState<ExitKind>("socks5");
  const [host, setHost] = useState("");
  const [port, setPort] = useState("1080");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [testResult, setTestResult] = useState<ProxyTest | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const payload: ProxyInput = {
    kind,
    host: host.trim(),
    port: parseInt(port.trim(), 10) || 1080,
    username: username.trim() || null,
    password: password.trim() || null,
  };

  const isValid = host.trim().length > 0 && !isNaN(parseInt(port, 10));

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

  return (
    <Modal
      title="Add Proxy to Pool"
      subtitle="Configure a dedicated SOCKS5 or HTTP proxy exit for imported Telegram accounts."
      icon={<Icon.Globe size={18} {...ICON} />}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="default"
            loading={testMutation.isPending}
            disabled={!isValid}
            onClick={() => testMutation.mutate()}
          >
            <Icon.Refresh size={12} {...ICON} />
            Test Connection
          </Button>
          <Button
            variant="primary"
            loading={saveMutation.isPending}
            disabled={!isValid}
            onClick={() => saveMutation.mutate()}
          >
            <Icon.Check size={12} {...ICON} />
            Save to Pool
          </Button>
        </>
      }
    >
      <form
        className="space-y-3.5"
        onSubmit={(e) => {
          e.preventDefault();
          if (isValid) testMutation.mutate();
        }}
      >
        {errorMsg && (
          <div className="rounded-md bg-bad-soft p-3 text-xs text-bad ring-1 ring-bad-line flex items-center gap-2">
            <Icon.Alert size={14} {...ICON} />
            <span>{errorMsg}</span>
          </div>
        )}

        <div className="grid grid-cols-3 gap-3">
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

          <div className="col-span-2">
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

        <div className="grid grid-cols-2 gap-3">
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
    </Modal>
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
          <span>How Kookeey Dynamic Proxy Works with Telegram Automation</span>
        </span>
        <span className="text-faint">{open ? "Hide guide" : "Show guide"}</span>
      </button>

      {open && (
        <div className="mt-3 space-y-2.5 border-t border-line pt-3 leading-relaxed text-muted">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="rounded-md border border-line bg-sunken/40 p-2.5 shadow-2xs">
              <p className="font-semibold text-ink flex items-center gap-1.5">
                <Icon.Badge size={12} {...ICON} className="text-accent" />
                Developer Account
              </p>
              <p className="mt-1 text-faint">
                Found under <strong className="text-ink">Account Setting</strong> on kookeey.net.
                The Developer ID and Developer Token authenticate the API and sign proxy commands.
              </p>
            </div>

            <div className="rounded-md border border-line bg-sunken/40 p-2.5 shadow-2xs">
              <p className="font-semibold text-ink flex items-center gap-1.5">
                <Icon.Secure size={12} {...ICON} className="text-good" />
                Residential Security
              </p>
              <p className="mt-1 text-faint">
                Found under <strong className="text-ink">Residential → Proxy Generator → Security</strong>.
                The Security Name and Security Pass provide the credentials for the SOCKS5 gateway.
              </p>
            </div>

            <div className="rounded-md border border-line bg-sunken/40 p-2.5 shadow-2xs">
              <p className="font-semibold text-ink flex items-center gap-1.5">
                <Icon.Globe size={12} {...ICON} className="text-accent" />
                Per-Session Isolation
              </p>
              <p className="mt-1 text-faint">
                Dials connect to <strong className="text-ink">gate.kookeey.info:1000</strong>. Each imported
                Telegram account rotates to a dedicated residential IP, preventing bans and rate limits.
              </p>
            </div>
          </div>

          <p className="text-2xs text-faint">
            Note: All credentials (developer token, proxy password) are sealed using AES-256-GCM in the app vault.
            They are never logged or exposed in plaintext.
          </p>
        </div>
      )}
    </section>
  );
}
