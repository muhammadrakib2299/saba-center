/** Connects → Proxy: provider credentials and the exits in service. */

import { useEffect, useMemo, useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { ProxyRow } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column, type SortState } from "../../components/table";
import { useToast } from "../../components/toast";
import {
  Button,
  ConfirmDialog,
  CopyButton,
  EmptyState,
  IconButton,
  Panel,
  Pill,
  RelativeTime,
  SearchInput,
  Segmented,
  Toggle,
  selectSmClass,
  problemOf,
} from "../../components/ui";
import type { Tone } from "../../components/ui";
import { Tooltip } from "../../components/tooltip";
import {
  checkSaid,
  everyExitIsShown,
  exitQuery,
  exitTabs,
  exitsLeftOutSaid,
  filtering,
  orderOfExits,
  ticksStillShown,
  type ExitFilters,
} from "./exitList";
import { ProviderCard } from "./ProviderCard";
import { VENDOR_NAME, disconnectedToast, type ProviderView } from "./providerCardState";
import { ProviderBadge } from "../../components/provider";

/** What the exit answered, in words. `health` says whether to trust it; this says why. */
const EXIT_REASON: Record<string, string> = {
  reachable: "Dialled OK",
  no_telegram: "Does not carry Telegram",
  auth_failed: "Credentials rejected",
  refused: "Connection refused",
  unreachable: "Not answering",
  dns_failed: "DNS resolution failed",
  no_proxy: "No proxy configured",
  unsupported: "Unsupported protocol",
  tcp_only: "TCP open, credentials not tested",
  not_connected: "Proxy account not connected — not dialled",
};

const HEALTH_TONE: Record<string, Tone> = {
  ok: "good",
  degraded: "warn",
  dead: "bad",
};

/** How many exits are not answering. Read by Connects for the Proxy tab's badge — as a count
 *  the server makes (D264): it used to fetch every exit in service to count the dead ones
 *  here, on every tab of Connects, and with 40,000 exits that request took a minute. */
export function useDeadExits(): number {
  const counts = useQuery({ queryKey: ["proxies", "counts", {}], queryFn: () => api.proxyCounts() });
  return counts.data?.dead ?? 0;
}

/** Connects → Proxy: one card per vendor, then every exit in service. */
export function ProxyTab({
  onConnectProvider,
}: {
  onConnectProvider: (vendor?: "kookeey" | "nodemaven") => void;
}) {
  return (
    <div className="flex flex-col gap-4">
      <MultiProviderSection onConnect={onConnectProvider} />
      <ExitsPanel onConnectProvider={() => onConnectProvider()} />
    </div>
  );
}

/* ====================================================================== Provider cards */

const EMPTY_EXITS = { total: 0, ok: 0, degraded: 0, dead: 0, unknown: 0 };

function MultiProviderSection({
  onConnect,
}: {
  onConnect: (vendor?: "kookeey" | "nodemaven") => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const query = useQuery({ queryKey: ["proxy-provider"], queryFn: api.proxyProvider });
  const data = query.data;
  const [disconnecting, setDisconnecting] = useState<"kookeey" | "nodemaven" | null>(null);

  const settle = {
    onSuccess: (after: { source?: string | null } | null) => {
      const vendor = disconnecting;
      setDisconnecting(null);
      queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      if (vendor) {
        const said = disconnectedToast(vendor, after);
        toast.success(said.title, said.detail);
      }
    },
    onError: (error: unknown) => {
      setDisconnecting(null);
      toast.error("Could not disconnect", problemOf(error)?.detail);
    },
  };
  const disconnectKookeey = useMutation({ mutationFn: api.disconnectProxyProvider, ...settle });
  const disconnectNodeMaven = useMutation({ mutationFn: api.disconnectNodeMavenProvider, ...settle });

  const providers = data?.providers ?? [];
  const kookeey: ProviderView = providers.find((p) => p.id === "kookeey") ?? {
    connected: data?.connected ?? false,
    source: data?.source ?? null,
    locked: data?.locked ?? false,
    gateway: data?.gateway ?? "gate.kookeey.info:1000",
    exits: data?.exits ?? EMPTY_EXITS,
  };
  const nodemaven: ProviderView = providers.find((p) => p.id === "nodemaven") ?? {
    connected: false,
    gateway: "gate.nodemaven.com:1080",
    exits: EMPTY_EXITS,
  };

  const card = (vendor: "kookeey" | "nodemaven", provider: ProviderView, tourId?: string) => (
    <ProviderCard
      vendor={vendor}
      provider={provider}
      tourId={tourId}
      loading={query.isLoading}
      error={query.error}
      onRetry={() => query.refetch()}
      onConnect={() => onConnect(vendor)}
      onDisconnect={() => setDisconnecting(vendor)}
      several={kookeey.connected && nodemaven.connected}
    />
  );

  return (
    <>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {card("kookeey", kookeey, "proxy-account")}
        {card("nodemaven", nodemaven)}
      </div>
      {disconnecting && (
        <ConfirmDialog
          title={`Disconnect ${VENDOR_NAME[disconnecting]}?`}
          tone="danger"
          body="Its credentials leave the vault. Accounts on it dial through another provider, or from this machine."
          confirmLabel="Disconnect"
          cancelLabel="Keep"
          loading={disconnectKookeey.isPending || disconnectNodeMaven.isPending}
          onConfirm={() => (disconnecting === "nodemaven" ? disconnectNodeMaven.mutate() : disconnectKookeey.mutate())}
          onCancel={() => setDisconnecting(null)}
        />
      )}
    </>
  );
}

/* ====================================================================== Exits */

/** Every exit in service: health, who dials through it, and retiring the idle ones. */
export function ExitsPanel({
  onConnectProvider,
}: {
  onConnectProvider?: () => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();

  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());

  const [filterTab, setFilterTab] = useState<ExitFilters["tab"]>("all");
  const [protocolFilter, setProtocolFilter] = useState<ExitFilters["protocol"]>("all");
  const [providerFilter, setProviderFilter] = useState<ExitFilters["provider"]>("all");
  const [usageFilter, setUsageFilter] = useState<ExitFilters["usage"]>("all");
  const [searchTerm, setSearchTerm] = useState("");
  /* The search is a question to the server now, so it is asked when the typing pauses and
     not once a letter. */
  const [searchAsked, setSearchAsked] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setSearchAsked(searchTerm), 250);
    return () => clearTimeout(timer);
  }, [searchTerm]);

  const [retiringId, setRetiringId] = useState<number | null>(null);
  const [batchRetireConfirmOpen, setBatchRetireConfirmOpen] = useState(false);
  const [batchRetiring, setBatchRetiring] = useState(false);

  const [autoRefresh, setAutoRefresh] = useState(true);
  const [lastCheckTime, setLastCheckTime] = useState<Date>(new Date());

  /* A page of the exits, and the counts of all of them (D264, `exitList.ts`). The filters are
     the server's to apply: with a list that is cut, *Failing* asked of the rows on screen
     would be the failing among the first five hundred. Both are keyed under `["proxies"]`, so
     everything that invalidates the list re-reads the counts with it. */
  const filters: ExitFilters = {
    tab: filterTab,
    protocol: protocolFilter,
    provider: providerFilter,
    usage: usageFilter,
    search: searchAsked,
  };
  const asked = exitQuery(filters);
  const proxies = useQuery({
    queryKey: ["proxies", "list", asked],
    queryFn: async () => {
      const data = await api.proxies(asked);
      setLastCheckTime(new Date());
      return data;
    },
    refetchInterval: autoRefresh ? 30000 : false,
    placeholderData: keepPreviousData,
  });
  const counts = useQuery({
    queryKey: ["proxies", "counts", asked],
    queryFn: () => api.proxyCounts(asked),
    refetchInterval: autoRefresh ? 30000 : false,
    placeholderData: keepPreviousData,
  });

  const rows = proxies.data ?? [];
  const inService = counts.data?.total ?? rows.length;

  const check = useMutation({
    mutationFn: api.checkProxies,
    onSuccess: (answer) => {
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      setLastCheckTime(new Date());
      const said = checkSaid(answer);
      if (said.ok) toast.success(said.title, said.body);
      else toast.error(said.title, said.body);
    },
    onError: (error) => toast.error("Check failed", problemOf(error)?.detail),
  });

  const removeMutation = useMutation({
    mutationFn: (id: number) => api.removeProxy(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
      toast.success("Exit retired");
      setRetiringId(null);
    },
    onError: (error) => {
      setRetiringId(null);
      toast.error("Could not retire", problemOf(error)?.detail);
    },
  });

  /* A tick goes with its row (`ticksStillShown`): a filter, a search or a retirement takes
     rows off the list, and a tick left on one was counted in the bar and passed over by
     *Copy* and *Retire*. Only a fresh answer prunes; the rows kept on screen while the next
     view loads are the last view's. */
  useEffect(() => {
    if (!proxies.data || proxies.isPlaceholderData) return;
    const shown = proxies.data;
    setSelectedIds((ticked) => ticksStillShown(ticked, shown));
  }, [proxies.data, proxies.isPlaceholderData]);

  const selectedRows = useMemo(() => {
    return rows.filter((r) => selectedIds.has(String(r.id)));
  }, [rows, selectedIds]);

  const lockedSelected = selectedRows.filter((r) => r.accounts > 0);
  const safeSelected = selectedRows.filter((r) => r.accounts === 0);

  const handleBatchCopy = () => {
    if (!selectedRows.length) return;
    const endpoints = selectedRows.map((r) => `${r.kind}://${r.host}:${r.port}`).join("\n");
    navigator.clipboard.writeText(endpoints);
    toast.success("Copied", `${selectedRows.length} exit(s)`);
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
    toast.success("Retired", `${successCount} exit(s)`);
  };

  const hasActiveFilters = filtering({ ...filters, search: searchTerm });
  const leftOut = exitsLeftOutSaid(rows.length, counts.data?.matching ?? rows.length, filtering(filters));

  const resetAllFilters = () => {
    setFilterTab("all");
    setProtocolFilter("all");
    setProviderFilter("all");
    setUsageFilter("all");
    setSearchTerm("");
  };

  const single = !hasActiveFilters && inService === 1 && (rows[0]?.accounts ?? 0) > 1;

  const endpoint = (row: ProxyRow) => `${row.kind}://${row.host}:${row.port}`;
  const vendorOf = (row: ProxyRow) => {
    const host = row.host.toLowerCase();
    return host.includes("kookeey") ? "kookeey" : host.includes("nodemaven") ? "nodemaven" : null;
  };

  /* No column filters: the tabs and the search box are the filters, and the server applies
     them to every exit. And the table puts the rows in an order of its own only when they are
     all here (`everyExitIsShown`): over a list cut to five hundred, *the busiest* would be
     the busiest of those that arrived (review, 2026-12-23). */
  const whole = everyExitIsShown(rows.length, counts.data?.matching);
  /* The order is kept here and not in the table, so that it can be withheld: a table goes on
     ordering by what it was last given, also when the heading can no longer be clicked. */
  const [order, setOrder] = useState<SortState>(null);
  const columns: Column<ProxyRow>[] = [
    {
      key: "exit",
      header: "Exit",
      value: endpoint,
      render: (row) => (
        <span className="flex items-center gap-2">
          <span className="font-mono text-2xs text-muted">{row.kind.toUpperCase()}</span>
          <span className="font-mono text-sm text-ink">
            {row.host}:{row.port}
          </span>
          {row.has_credentials && <span className="text-xs text-faint">auth</span>}
          <ProviderBadge provider={vendorOf(row)} />
          {row.saved && (
            <Tooltip tip="Kept in the pool for imported accounts while unassigned">
              <span>
                <Pill value="saved" kind="plain" size="sm" tone="neutral" />
              </span>
            </Tooltip>
          )}
        </span>
      ),
    },
    {
      key: "health",
      header: "Health",
      width: "220px",
      value: (row) => row.health,
      render: (row) => (
        <Tooltip tip={row.last_detail ?? undefined}>
          <span className="flex items-center gap-2">
            <Pill
              value={row.health === "ok" ? "answering" : row.health}
              kind="plain"
              dot
              tone={HEALTH_TONE[row.health] ?? "neutral"}
            />
            {row.last_code && row.last_code !== "reachable" && (
              <span className="max-w-[130px] truncate text-xs text-bad">
                {EXIT_REASON[row.last_code] ?? row.last_code}
              </span>
            )}
            {row.fail_count > 0 && (
              <span className="font-mono text-2xs text-bad">
                ×{row.fail_count}
              </span>
            )}
          </span>
        </Tooltip>
      ),
    },
    {
      key: "accounts",
      header: "Accounts",
      width: "100px",
      align: "right",
      sortable: whole,
      value: (row) => row.accounts,
      render: (row) =>
        row.accounts > 0 ? (
          <Tooltip tip={`${row.accounts} account(s) dial through this exit, so it cannot be retired`}>
            <span className="inline-flex cursor-help items-center gap-1 font-mono text-sm text-ink">
              <Icon.Lock size={11} {...ICON} className="shrink-0 text-warn" />
              {row.accounts}
            </span>
          </Tooltip>
        ) : (
          <span className="font-mono text-sm text-faint">0</span>
        ),
    },
    {
      key: "checked",
      header: "Checked",
      width: "110px",
      sortable: whole,
      value: (row) => row.last_check_at ?? "",
      render: (row) => (
        <span className="text-xs text-muted">
          <RelativeTime value={row.last_check_at} />
        </span>
      ),
    },
  ];

  // The server's counts of every exit, not of the rows on screen (`exitList.ts`).
  const tabs = exitTabs(counts.data);

  return (
    <Panel
      title="Exits"
      icon={<Icon.Globe {...ICON} />}
      meta={inService ? `checked ${lastCheckTime.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}` : undefined}
      hint="Every imported account dials Telegram through one of these"
      tourId="exits"
      flush
      actions={
        <span className="flex items-center gap-3">
          <label className="flex items-center gap-1.5 text-sm text-muted">
            <Toggle size="sm" checked={autoRefresh} onChange={setAutoRefresh} label="Re-read every 30 s" />
            Auto
          </label>
          <Button size="sm" loading={check.isPending} onClick={() => check.mutate()} disabled={!inService}>
            <Icon.Verify {...ICON} />
            Check exits
          </Button>
        </span>
      }
      footer={single ? "One exit serves every account: if it fails, every offer fails at once" : undefined}
    >
      <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2">
        <Segmented size="sm" ariaLabel="Health" value={filterTab} onChange={setFilterTab} options={tabs} />
        <select
          aria-label="Provider"
          value={providerFilter}
          onChange={(e) => setProviderFilter(e.target.value as typeof providerFilter)}
          className={selectSmClass}
        >
          <option value="all">Every provider</option>
          <option value="kookeey">Kookeey</option>
          <option value="nodemaven">NodeMaven</option>
        </select>
        <select
          aria-label="Protocol"
          value={protocolFilter}
          onChange={(e) => setProtocolFilter(e.target.value as typeof protocolFilter)}
          className={selectSmClass}
        >
          <option value="all">Every protocol</option>
          <option value="socks5">SOCKS5</option>
          <option value="http">HTTP</option>
        </select>
        <select
          aria-label="Use"
          value={usageFilter}
          onChange={(e) => setUsageFilter(e.target.value as typeof usageFilter)}
          className={selectSmClass}
        >
          <option value="all">In use or idle</option>
          <option value="in_use">In use</option>
          <option value="idle">Idle</option>
        </select>
        {hasActiveFilters && (
          <Button size="sm" variant="link" onClick={resetAllFilters}>
            Clear
          </Button>
        )}
        <SearchInput
          value={searchTerm}
          onChange={setSearchTerm}
          placeholder="Search host, port or error"
          className="ml-auto w-full sm:w-64"
        />
      </div>

      {leftOut && <p className="border-b border-line px-3 py-1.5 text-sm text-muted">{leftOut}</p>}

      <DataTable
        id="exits"
        rows={rows}
        columns={columns}
        getKey={(row) => String(row.id)}
        loading={proxies.isLoading}
        error={proxies.error}
        onRetry={() => proxies.refetch()}
        rowTone={(row) => (row.health === "dead" ? "bad" : undefined)}
        dense
        searchable={false}
        sort={orderOfExits(order, whole)}
        onSortChange={setOrder}
        selected={selectedIds}
        onSelectedChange={setSelectedIds}
        selectionNote={(selected) =>
          selected.size ? (
            <span className="text-2xs text-muted">
              {safeSelected.length} idle · {lockedSelected.length} in use
            </span>
          ) : null
        }
        selectionActions={() => (
          <div className="flex items-center gap-2">
            <Button size="sm" onClick={handleBatchCopy}>
              <Icon.Copy {...ICON} />
              Copy
            </Button>
            <Button
              size="sm"
              variant="ghost"
              className="text-bad hover:bg-bad-soft"
              disabled={safeSelected.length === 0}
              onClick={() => setBatchRetireConfirmOpen(true)}
              title={safeSelected.length === 0 ? "Every selected exit is in use" : undefined}
            >
              Retire {safeSelected.length || ""}
            </Button>
          </div>
        )}
        actions={(row) => (
          <div className="flex items-center justify-end gap-1">
            <CopyButton value={endpoint(row)} size="sm" />
            {row.accounts === 0 && (
              <IconButton size="sm" label="Retire this exit" tone="danger" onClick={() => setRetiringId(row.id)}>
                <Icon.Delete {...ICON} />
              </IconButton>
            )}
          </div>
        )}
        actionsWidth="72px"
        empty={
          inService > 0 ? (
            <EmptyState
              title="No exit matches"
              icon={<Icon.Search size={16} {...ICON} />}
              action={
                hasActiveFilters ? (
                  <Button size="sm" onClick={resetAllFilters}>
                    Clear filters
                  </Button>
                ) : undefined
              }
              compact
            />
          ) : (
            <EmptyState
              title="No exits yet"
              hint="Imports bring their own, or connect a provider"
              icon={<Icon.Globe size={16} {...ICON} />}
              action={
                onConnectProvider ? (
                  <Button size="sm" variant="primary" onClick={onConnectProvider}>
                    Connect a provider
                  </Button>
                ) : undefined
              }
            />
          )
        }
      />

      {retiringId !== null && (
        <ConfirmDialog
          title="Retire this exit?"
          tone="danger"
          body="It leaves the pool. No account dials through it."
          confirmLabel="Retire"
          cancelLabel="Keep"
          loading={removeMutation.isPending}
          onConfirm={() => removeMutation.mutate(retiringId)}
          onCancel={() => setRetiringId(null)}
        />
      )}

      {batchRetireConfirmOpen && (
        <ConfirmDialog
          title={`Retire ${safeSelected.length} idle exit${safeSelected.length === 1 ? "" : "s"}?`}
          tone="danger"
          body={
            lockedSelected.length
              ? `${lockedSelected.length} selected exit(s) are in use and stay.`
              : "They leave the pool. No account dials through them."
          }
          confirmLabel="Retire"
          cancelLabel="Keep"
          loading={batchRetiring}
          onConfirm={handleBatchRetire}
          onCancel={() => setBatchRetireConfirmOpen(false)}
        />
      )}
    </Panel>
  );
}
