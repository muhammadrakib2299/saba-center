/**
 * Connects → Proxy — the dynamic proxy system, provider credentials, and exits in service.
 *
 * Fully dynamic proxy workflow modeled after the Telegram Accounts center:
 * - Kookeey Developer Identity: Developer ID + Developer Token sealed in AES-GCM vault
 * - Residential Security: Proxy Username & Password for residential IP rotation
 * - SOCKS5 Dynamic Gateway: Dials through gate.kookeey.info:1000 with session isolation
 * - Every Exit in Service: Monitored with live health checks, latency tracking & diagnostics
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { ProxyProvider, ProxyRow } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { useToast } from "../../components/toast";
import {
  Button,
  ConfirmDialog,
  CopyButton,
  EmptyState,
  Panel,
  Pill,
  RelativeTime,
  cx,
  problemOf,
} from "../../components/ui";
import type { Tone } from "../../components/ui";
import { Tooltip } from "../../components/tooltip";
import { Figure } from "./ProxyModals";

/** What the exit answered, in words. `health` says whether to trust it; this says why. */
const EXIT_REASON: Record<string, string> = {
  reachable: "dialled OK",
  auth_failed: "credentials rejected",
  refused: "connection refused",
  unreachable: "not answering",
  dns_failed: "will not resolve DNS",
  no_proxy: "no proxy configured",
  unsupported: "unsupported protocol",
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

/** The whole tab: Provider Hero Card, Exits Explorer, and Dynamic Workflow Architecture. */
export function ProxyTab({ onConnectProvider }: { onConnectProvider: () => void }) {
  return (
    <div className="flex flex-col gap-3">
      <ProviderCard onConnect={onConnectProvider} />
      <ExitsPanel />
      <WorkflowGuide />
    </div>
  );
}

/* ====================================================================== Provider Hero Card */

function providerStatus(provider: ProxyProvider | undefined): { label: string; tone: Tone } {
  if (!provider) return { label: "loading", tone: "neutral" };
  if (provider.locked) return { label: "locked", tone: "warn" };
  if (!provider.connected) return { label: "not connected", tone: "bad" };
  return { label: provider.source === "app" ? "connected" : "from .env", tone: "good" };
}

/**
 * Modern Provider Hero Card — displays the active Kookeey residential proxy identity,
 * sealed credentials in vault, gateway connectivity, and responsive workflow triggers.
 */
function ProviderCard({ onConnect }: { onConnect: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const query = useQuery({ queryKey: ["proxy-provider"], queryFn: api.proxyProvider });
  const provider = query.data;
  const [disconnecting, setDisconnecting] = useState(false);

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

  const disconnect = useMutation({
    mutationFn: api.disconnectProxyProvider,
    onSuccess: (state) => {
      setDisconnecting(false);
      queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      toast.success(
        "Proxy account disconnected",
        state.source === "env"
          ? "Dials use the fallback identity in .env again, from the very next dial."
          : "Nothing is connected now: kookeey exits cannot sign in until one is connected.",
      );
    },
    onError: (error) => {
      setDisconnecting(false);
      toast.error("Could not disconnect", problemOf(error)?.detail);
    },
  });

  const reverify = useMutation({
    mutationFn: api.reverifyProxyProvider,
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      toast.success(
        `${result.queued} verification${result.queued === 1 ? "" : "s"} queued`,
        result.skipped.length
          ? `${result.skipped.length} skipped: ${result.skipped[0].reason}`
          : "Inventory shows each verdict as it lands.",
      );
    },
    onError: (error) => toast.error("Could not queue them", problemOf(error)?.detail),
  });

  const status = providerStatus(provider);
  const exits = provider?.exits ?? { total: 0, ok: 0, degraded: 0, dead: 0, unknown: 0 };
  const waiting = provider?.unreachable_accounts ?? 0;
  const isConnected = provider?.connected ?? false;

  return (
    <section className="panel flex min-w-0 flex-col overflow-hidden" data-tour="proxy-account">
      {/* Top Banner / Identity Overview */}
      <div className="flex flex-col gap-3 p-4 sm:flex-row sm:items-start sm:gap-4">
        <div className="relative flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-accent-soft text-accent ring-1 ring-accent-line">
          <Icon.Globe size={24} {...ICON} />
          {isConnected && (
            <span className="absolute -bottom-0.5 -right-0.5 flex h-3.5 w-3.5 items-center justify-center rounded-full bg-surface ring-2 ring-surface">
              <span className="h-2 w-2 rounded-full bg-good animate-pulse" />
            </span>
          )}
        </div>

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold text-ink">
              Kookeey Residential Dynamic Proxy
            </h2>
            <Pill size="sm" kind="plain" dot tone={status.tone} value={status.label} />
            {provider?.source === "app" && (
              <span className="inline-flex items-center gap-1 rounded-full bg-good-soft px-2 py-0.5 text-2xs font-medium text-good ring-1 ring-good/25">
                <Icon.Vault size={10} {...ICON} />
                AES-GCM Sealed
              </span>
            )}
            <span className="inline-flex items-center gap-1 rounded-full bg-sunken px-2 py-0.5 text-2xs font-medium text-muted ring-1 ring-line">
              <Icon.Sparkles size={10} {...ICON} />
              Session Rotation
            </span>
          </div>

          <p className="mt-1 text-sm leading-relaxed text-muted">
            {!provider ? (
              "Reading the proxy provider credentials…"
            ) : provider.locked ? (
              "Connected here, but the vault is locked — unlock the app to resume dynamic proxy dials."
            ) : provider.source === "app" ? (
              <>
                Connected dynamically in app
                {provider.connected_at && (
                  <>
                    {" "}
                    <RelativeTime value={provider.connected_at} />
                  </>
                )}
                {provider.connected_by && <> by {provider.connected_by}</>} — sealed in vault and used ahead of .env by every Telegram account dial.
              </>
            ) : provider.source === "env" ? (
              "Read from .env when the app started. Connect here to manage Developer Token and credentials dynamically without restart."
            ) : (
              "No proxy account connected — imported Telegram accounts dialing through kookeey residential exits will remain unreachable."
            )}
          </p>

          {/* Dynamic Identity Badges */}
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {provider?.developer_id && (
              <IdentityBadge
                icon={<Icon.Badge size={11} {...ICON} />}
                label="Developer ID"
                value={provider.developer_id}
              />
            )}
            {provider?.developer_token_hint && (
              <IdentityBadge
                icon={<Icon.Vault size={11} {...ICON} />}
                label="Developer Token"
                value={provider.developer_token_hint}
                hint="Sealed in vault"
              />
            )}
            {provider?.security_name_hint && (
              <IdentityBadge
                icon={<Icon.Secure size={11} {...ICON} />}
                label="Proxy Username"
                value={provider.security_name_hint}
              />
            )}
            {provider?.gateway && (
              <IdentityBadge
                icon={<Icon.Globe size={11} {...ICON} />}
                label="SOCKS5 Gateway"
                value={provider.gateway}
              />
            )}
          </div>
        </div>
      </div>

      {/* Dynamic 4-Stage Workflow Pipeline */}
      <div className="border-t border-line bg-surface/40 p-3 sm:px-4">
        <WorkflowPipeline provider={provider} exits={exits} />
      </div>

      {/* KPI Metrics Figures */}
      <div className="grid grid-cols-2 gap-px border-y border-line bg-line sm:grid-cols-4">
        <Figure label="Exits in Service" value={exits.total} />
        <Figure
          label="Answering OK"
          value={exits.ok}
          tone={exits.ok ? "good" : undefined}
        />
        <Figure
          label="Failing / Down"
          value={exits.dead + exits.degraded}
          tone={exits.dead + exits.degraded ? "bad" : undefined}
        />
        <Figure label="Untested" value={exits.unknown} />
      </div>

      {/* Unreachable Accounts Queue Warning */}
      {waiting > 0 && (
        <div className="flex flex-col gap-2 border-b border-line bg-warn-soft/40 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-2 text-sm text-warn-ink">
            <Icon.Inventory size={15} {...ICON} className="shrink-0 text-warn" />
            <span>
              <strong className="font-semibold">{waiting}</strong> account
              {waiting === 1 ? " is" : "s are"} unreachable due to failed proxy dials.
            </span>
          </div>
          {provider?.connected && (
            <Button
              size="sm"
              variant="primary"
              loading={reverify.isPending}
              onClick={() => reverify.mutate()}
            >
              <Icon.Check size={11} {...ICON} />
              Verify {waiting === 1 ? "it" : "all"} now
            </Button>
          )}
        </div>
      )}

      {/* Action Footer */}
      <div className="mt-auto flex flex-wrap items-center justify-between gap-2 border-t border-line bg-sunken px-4 py-3">
        <div className="flex items-center gap-2">
          <Button
            size="sm"
            variant={provider?.source === "app" ? "default" : "primary"}
            onClick={onConnect}
          >
            <Icon.Plus size={11} {...ICON} />
            {provider?.source === "app"
              ? "Replace Credentials…"
              : provider?.source === "env"
                ? "Connect Dynamically"
                : "Connect Proxy Account"}
          </Button>

          <Button
            size="sm"
            variant="default"
            loading={check.isPending}
            onClick={() => check.mutate()}
          >
            <Icon.Refresh size={11} {...ICON} />
            Check all exits
          </Button>
        </div>

        {provider?.source === "app" && (
          <Button size="sm" variant="ghost" onClick={() => setDisconnecting(true)}>
            <Icon.Delete size={11} {...ICON} />
            Disconnect
          </Button>
        )}
      </div>

      {disconnecting && (
        <ConfirmDialog
          title="Disconnect the proxy account?"
          tone="danger"
          icon={<Icon.Globe size={16} {...ICON} />}
          body={
            <>
              The proxy credentials stored in the vault will be removed.
              <span className="mt-2 block text-muted">
                {provider?.env_too
                  ? "Proxy dials will fall back to the credentials in .env from the very next dial."
                  : "Without connected proxy credentials, Telegram accounts requiring kookeey exits will fail to connect."}
              </span>
            </>
          }
          confirmLabel="Disconnect"
          cancelLabel="Keep connected"
          loading={disconnect.isPending}
          onConfirm={() => disconnect.mutate()}
          onCancel={() => setDisconnecting(false)}
        />
      )}
    </section>
  );
}

/** Chip showing a credential piece with label, mono value, and copy action */
function IdentityBadge({
  icon,
  label,
  value,
  hint,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  hint?: string;
}) {
  return (
    <div className="group inline-flex items-center gap-1.5 rounded-md bg-sunken px-2.5 py-1 text-xs text-muted ring-1 ring-line">
      <span className="text-faint">{icon}</span>
      <span className="text-faint">{label}:</span>
      <span className="font-mono font-medium text-ink">{value}</span>
      {hint && <span className="text-2xs text-good font-medium">({hint})</span>}
      <CopyButton value={value} size="sm" className="opacity-0 group-hover:opacity-100 transition-opacity ml-0.5" />
    </div>
  );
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
    <div className="grid grid-cols-1 gap-2 sm:grid-cols-4">
      {steps.map((step, idx) => (
        <div
          key={step.num}
          className={cx(
            "relative flex items-center gap-2.5 rounded-lg border p-2.5 transition-colors",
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

/** Every exit in service — interactive data table with search, filter tabs, and health diagnostics. */
export function ExitsPanel() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const proxies = useQuery({ queryKey: ["proxies"], queryFn: api.proxies });
  const rows = proxies.data ?? [];

  const [filterTab, setFilterTab] = useState<"all" | "ok" | "failing" | "saved">("all");
  const [searchTerm, setSearchTerm] = useState("");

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
        toast.success("Exits verified", `${checked.length} exits answered Telegram cleanly.`);
      }
    },
    onError: (error) => toast.error("Check failed", problemOf(error)?.detail),
  });

  const okCount = rows.filter((r) => r.health === "ok").length;
  const failingCount = rows.filter((r) => r.health === "dead" || r.health === "degraded").length;
  const savedCount = rows.filter((r) => r.saved).length;

  const filteredRows = useMemo(() => {
    return rows.filter((row) => {
      if (filterTab === "ok" && row.health !== "ok") return false;
      if (filterTab === "failing" && row.health === "ok") return false;
      if (filterTab === "saved" && !row.saved) return false;

      if (searchTerm.trim()) {
        const query = searchTerm.toLowerCase();
        const endpoint = `${row.kind}://${row.host}:${row.port}`.toLowerCase();
        const code = (row.last_code ?? "").toLowerCase();
        const detail = (row.last_detail ?? "").toLowerCase();
        return endpoint.includes(query) || code.includes(query) || detail.includes(query);
      }
      return true;
    });
  }, [rows, filterTab, searchTerm]);

  const single = rows.length === 1 && (rows[0]?.accounts ?? 0) > 1;

  const columns: Column<ProxyRow>[] = [
    {
      key: "exit",
      header: "Exit Endpoint",
      filter: "text",
      value: (row) => `${row.kind}://${row.host}:${row.port}`,
      render: (row) => (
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
          <CopyButton
            value={`${row.kind}://${row.host}:${row.port}`}
            className="opacity-0 group-hover:opacity-100 transition-opacity"
          />
          {row.saved && (
            <Tooltip tip="A saved proxy: offered by name in Change proxy, kept while it carries no account.">
              <span>
                <Pill value="saved" kind="plain" tone="accent" />
              </span>
            </Tooltip>
          )}
        </span>
      ),
    },
    {
      key: "health",
      header: "Health & Diagnostics",
      width: "240px",
      filter: "select",
      value: (row) => row.health,
      render: (row) => (
        <Tooltip tip={row.last_detail ?? (row.health === "ok" ? "Connected to Telegram DC" : undefined)}>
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
      width: "90px",
      align: "right",
      sortable: true,
      value: (row) => row.accounts,
      render: (row) => (
        <span className={cx("font-mono text-sm", row.accounts > 0 ? "font-semibold text-ink" : "text-faint")}>
          {row.accounts}
        </span>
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
      title="Every Exit in Service"
      icon={<Icon.Globe size={13} {...ICON} />}
      hint="every imported account dials Telegram through one of these"
      bodyClassName="p-0"
      actions={
        <div className="flex items-center gap-2">
          <Button size="sm" loading={check.isPending} onClick={() => check.mutate()}>
            <Icon.Refresh size={11} {...ICON} />
            Check now
          </Button>
        </div>
      }
      footer={
        single
          ? "One exit serves every account: if it fails, every telegram offer fails at once."
          : undefined
      }
    >
      {/* Sub-header Filter & Search Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-surface/50 px-3.5 py-2">
        <div className="flex items-center gap-1">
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
        </div>

        <div className="relative flex items-center">
          <Icon.Search size={12} {...ICON} className="absolute left-2.5 text-faint" />
          <input
            type="text"
            placeholder="Search host, port or error…"
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="h-7 w-48 sm:w-64 rounded-md border border-line bg-surface pl-7 pr-7 text-xs text-ink placeholder:text-faint focus:border-accent focus:outline-none"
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

      <DataTable
        id="exits"
        rows={filteredRows}
        columns={columns}
        getKey={(row) => row.id}
        loading={proxies.isLoading}
        error={proxies.error}
        onRetry={() => proxies.refetch()}
        rowTone={(row) => (row.health === "dead" ? "bad" : undefined)}
        dense
        searchable={false}
        empty={
          <EmptyState
            title={searchTerm || filterTab !== "all" ? "No matching exits" : "No exits in service"}
            hint={
              searchTerm || filterTab !== "all"
                ? "Try adjusting your search query or filter tab."
                : "Each imported account carries its own exit in its sidecar file; it appears here once the account is imported."
            }
            icon={<Icon.Globe size={16} {...ICON} />}
            compact
          />
        }
      />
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
        "inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-colors",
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
            ? "bg-accent text-surface"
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

/* ====================================================================== Workflow Guide */

/** Explainer card documenting the dynamic proxy architecture and Telegram safety */
function WorkflowGuide() {
  const [open, setOpen] = useState(false);

  return (
    <section className="rounded-lg border border-line bg-surface/40 p-3.5 text-xs">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        className="flex w-full items-center justify-between font-medium text-muted hover:text-ink"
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
            <div className="rounded-md border border-line bg-sunken/40 p-2.5">
              <p className="font-semibold text-ink flex items-center gap-1.5">
                <Icon.Badge size={12} {...ICON} className="text-accent" />
                Developer Account
              </p>
              <p className="mt-1 text-faint">
                Found under <strong className="text-ink">Account Setting</strong> on kookeey.net.
                The Developer ID and Developer Token authenticate the API and sign proxy commands.
              </p>
            </div>

            <div className="rounded-md border border-line bg-sunken/40 p-2.5">
              <p className="font-semibold text-ink flex items-center gap-1.5">
                <Icon.Secure size={12} {...ICON} className="text-good" />
                Residential Security
              </p>
              <p className="mt-1 text-faint">
                Found under <strong className="text-ink">Residential → Proxy Generator → Security</strong>.
                The Security Name and Security Pass provide the credentials for the SOCKS5 gateway.
              </p>
            </div>

            <div className="rounded-md border border-line bg-sunken/40 p-2.5">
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
