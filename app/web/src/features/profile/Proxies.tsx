/**
 * Connects → Proxy — the proxy account, the proxies saved for imported accounts, and every exit
 * in service.
 *
 * **It moved here from Activity on 2026-10-07 (todo.md §5), at the operator's request**, beside
 * the operator's own Telegram accounts: *Connects* is everything the app connects through. It
 * had moved once before, from Settings to Activity on 2026-09-11 (§219); both old links follow
 * it here rather than landing somewhere plausible but wrong.
 *
 * Laid out like the Telegram Accounts tab beside it — cards for the things the operator
 * connects, each with its own connect flow (`ProxyModals.tsx`, todo.md §7):
 *
 * - **The proxy account** — kookeey's security identity, which every imported account's exit is
 *   built from. Connected here it is sealed in the vault and used from the very next dial;
 *   `.env`'s is the fallback, read at startup. The card says which is in use, a masked hint of
 *   the name, and how the exits it opens are answering.
 * - **Saved proxies** — exits a provider handed over, tested and kept for imported accounts:
 *   offered by name in *Change proxy*, checked every hour, never retired while they wait. The
 *   operator's own connected accounts never use them; they connect from this machine's own
 *   address, as they always have.
 * - **Every exit in service**, saved ones marked, with *Check now* — the list Activity → Exits
 *   used to be. One line per endpoint is deliberate, and older than this file: a provider that
 *   varies only the password (kookeey puts the country there) would otherwise draw seven
 *   identical rows for one outage.
 *
 * Self-contained: each section owns its queries and its buttons, so the page hosting them needs
 * to know nothing but where to put them, and which modal its two buttons open.
 */

import { useState } from "react";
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
  auth_failed: "credentials rejected",
  refused: "refused",
  unreachable: "not answering",
  dns_failed: "will not resolve",
  no_proxy: "no proxy configured",
  unsupported: "unsupported type",
  tcp_only: "credentials not tested",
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

/** The header's one line about the tab, the way the Telegram Accounts tab has one. */
export function ProxySummary() {
  const proxies = useQuery({ queryKey: ["proxies"], queryFn: api.proxies });
  const rows = proxies.data ?? [];
  if (!rows.length) return null;
  const saved = rows.filter((row) => row.saved).length;
  const dead = rows.filter((row) => row.health === "dead").length;
  return (
    <span className="mr-1 hidden items-center gap-1.5 text-sm text-muted lg:flex">
      <span className="font-medium text-ink">{rows.length} in service</span>
      <span className="text-faint">·</span>
      <span>{saved} saved</span>
      <span className="text-faint">·</span>
      <span className={dead ? "text-bad" : undefined}>{dead} not answering</span>
    </span>
  );
}

/** The whole tab: the proxy account, the saved proxies, every exit in service. */
export function ProxyTab({
  onConnectProvider,
  onAddProxy,
}: {
  onConnectProvider: () => void;
  onAddProxy: () => void;
}) {
  return (
    <div className="flex flex-col gap-3">
      <ProviderCard onConnect={onConnectProvider} />
      <SavedProxies onAdd={onAddProxy} />
      <ExitsPanel />
    </div>
  );
}

/* ====================================================================== the proxy account */

function providerStatus(provider: ProxyProvider | undefined): { label: string; tone: Tone } {
  if (!provider) return { label: "loading", tone: "neutral" };
  if (provider.locked) return { label: "locked", tone: "warn" };
  if (!provider.connected) return { label: "not connected", tone: "bad" };
  return { label: provider.source === "app" ? "connected" : "from .env", tone: "good" };
}

/**
 * The proxy account, as a card beside the Telegram accounts' — what it is, where it comes from,
 * and whether the exits it opens are answering. Its buttons open the connect flow, take it out
 * of the app again, and verify the accounts it had left unreachable.
 */
function ProviderCard({ onConnect }: { onConnect: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const query = useQuery({ queryKey: ["proxy-provider"], queryFn: api.proxyProvider });
  const provider = query.data;
  const [disconnecting, setDisconnecting] = useState(false);

  const disconnect = useMutation({
    mutationFn: api.disconnectProxyProvider,
    onSuccess: (state) => {
      setDisconnecting(false);
      queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
      toast.success(
        "Proxy account disconnected",
        state.source === "env"
          ? "Dials use the identity in .env again, from the very next one."
          : "Nothing is connected now: kookeey exits cannot sign in until one is.",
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

  return (
    <section className="panel flex min-w-0 flex-col overflow-hidden">
      <div className="flex items-start gap-3 p-3.5">
        <span className="flex h-[44px] w-[44px] shrink-0 items-center justify-center rounded-full bg-accent-soft text-accent">
          <Icon.Globe size={20} {...ICON} />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <p className="truncate text-base font-semibold text-ink">Proxy account · kookeey</p>
            <Pill size="sm" kind="plain" dot tone={status.tone} value={status.label} />
          </div>
          <p className="mt-0.5 text-sm text-muted">
            {!provider ? (
              "Reading the proxy account…"
            ) : provider.locked ? (
              "Connected here, but the vault is locked — unlock the app and every kookeey dial can use it again."
            ) : provider.source === "app" ? (
              <>
                Connected here
                {provider.connected_at && (
                  <>
                    {" "}
                    <RelativeTime value={provider.connected_at} />
                  </>
                )}
                {provider.connected_by && <> by {provider.connected_by}</>} — sealed in the vault,
                used by every kookeey dial{provider.env_too ? ", ahead of .env's" : ""}.
              </>
            ) : provider.source === "env" ? (
              "Read from .env when the app started. Connect it here to change it without a restart."
            ) : (
              "Not connected — imported accounts on kookeey exits cannot sign in until it is."
            )}
          </p>
          <div className="mt-1.5 flex flex-wrap items-center gap-1">
            {provider?.security_name_hint && (
              <Chip icon={<Icon.Secure size={10} {...ICON} />}>
                name <span className="font-mono">{provider.security_name_hint}</span>
              </Chip>
            )}
            {provider?.developer_id && (
              <Chip icon={<Icon.Badge size={10} {...ICON} />}>
                developer <span className="font-mono">{provider.developer_id}</span>
              </Chip>
            )}
            {provider && (
              <Chip icon={<Icon.Globe size={10} {...ICON} />}>
                <span className="font-mono">{provider.gateway}</span>
              </Chip>
            )}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-4 gap-px border-y border-line bg-line">
        <Figure label="Exits" value={exits.total} />
        <Figure label="Answering" value={exits.ok} tone={exits.ok ? "good" : undefined} />
        <Figure
          label="Failing"
          value={exits.dead + exits.degraded}
          tone={exits.dead + exits.degraded ? "bad" : undefined}
        />
        <Figure label="Untested" value={exits.unknown} />
      </div>

      {waiting > 0 && (
        <div className="flex items-center gap-2 border-b border-line px-3.5 py-2 text-sm text-muted">
          <Icon.Inventory size={13} {...ICON} className="shrink-0 text-faint" />
          <span className="min-w-0 flex-1">
            <span className="font-medium text-ink">{waiting}</span> account
            {waiting === 1 ? " is" : "s are"} unreachable through a kookeey exit.
          </span>
          {provider?.connected && (
            <button
              type="button"
              className="shrink-0 font-medium text-accent hover:underline disabled:opacity-50"
              disabled={reverify.isPending}
              onClick={() => reverify.mutate()}
            >
              Verify {waiting === 1 ? "it" : "them"} now
            </button>
          )}
        </div>
      )}

      <div className="mt-auto flex items-center gap-1.5 border-t border-line bg-sunken px-3.5 py-2.5">
        <Button size="sm" variant={provider?.source === "app" ? "default" : "primary"} onClick={onConnect}>
          <Icon.Plus size={11} {...ICON} />
          {provider?.source === "app"
            ? "Replace…"
            : provider?.source === "env"
              ? "Connect here"
              : "Connect proxy account"}
        </Button>
        {provider?.source === "app" && (
          <Button size="sm" variant="ghost" onClick={() => setDisconnecting(true)}>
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
              The identity connected here is forgotten and its sealed copy deleted.
              <span className="mt-2 block text-muted">
                {provider?.env_too
                  ? "Dials fall back to the identity in .env from the very next one."
                  : "Nothing else carries one: kookeey exits will refuse every account until a proxy account is connected again."}
              </span>
            </>
          }
          confirmLabel="Disconnect"
          cancelLabel="Keep it"
          loading={disconnect.isPending}
          onConfirm={() => disconnect.mutate()}
          onCancel={() => setDisconnecting(false)}
        />
      )}
    </section>
  );
}

function Chip({ icon, children }: { icon: React.ReactNode; children: React.ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-sunken px-2 py-0.5 text-xs font-medium text-muted ring-1 ring-line">
      {icon}
      {children}
    </span>
  );
}

/* ======================================================================= saved proxies */

/** Each saved proxy as a card: what it is, whether it answers, how many accounts it carries. */
function SavedProxies({ onAdd }: { onAdd: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const proxies = useQuery({ queryKey: ["proxies"], queryFn: api.proxies });
  const saved = (proxies.data ?? []).filter((row) => row.saved);
  const [removing, setRemoving] = useState<ProxyRow | null>(null);

  const remove = useMutation({
    mutationFn: (id: number) => api.removeProxy(id),
    onSuccess: (row) => {
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      setRemoving(null);
      toast.success("Proxy removed", `${row.kind}://${row.host}:${row.port} is off the list.`);
    },
    onError: (error) => {
      setRemoving(null);
      toast.error("Not removed", problemOf(error)?.detail);
    },
  });

  return (
    <Panel
      title="Saved proxies"
      icon={<Icon.Globe size={13} {...ICON} />}
      hint="typed in, tested, and kept for imported accounts"
      actions={
        <Button size="sm" onClick={onAdd}>
          <Icon.Plus size={11} {...ICON} />
          Add a proxy
        </Button>
      }
    >
      {saved.length === 0 ? (
        <EmptyState
          title="No saved proxies yet"
          hint="Add one a provider handed over: it is tested before it is kept, and offered by name in Change proxy."
          icon={<Icon.Globe size={16} {...ICON} />}
          compact
          action={
            <Button size="sm" variant="primary" onClick={onAdd}>
              <Icon.Plus size={11} {...ICON} />
              Add a proxy
            </Button>
          }
        />
      ) : (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(300px,1fr))] gap-3">
          {saved.map((row) => (
            <SavedProxyCard key={row.id} row={row} onRemove={() => setRemoving(row)} />
          ))}
        </div>
      )}

      {removing && (
        <ConfirmDialog
          title="Remove this proxy?"
          tone="danger"
          icon={<Icon.Delete size={16} {...ICON} />}
          body={
            <>
              <span className="font-mono">
                {removing.kind}://{removing.host}:{removing.port}
              </span>{" "}
              leaves the list and is no longer offered in Change proxy.
              <span className="mt-2 block text-muted">
                It is retired, not deleted: its sealed credential stays, and saving the same proxy
                again brings it back. While an account still dials through it, it cannot be
                removed — move those accounts first.
              </span>
            </>
          }
          confirmLabel="Remove"
          cancelLabel="Keep it"
          loading={remove.isPending}
          onConfirm={() => remove.mutate(removing.id)}
          onCancel={() => setRemoving(null)}
        />
      )}
    </Panel>
  );
}

function SavedProxyCard({ row, onRemove }: { row: ProxyRow; onRemove: () => void }) {
  return (
    <section className="panel flex min-w-0 flex-col overflow-hidden">
      <div className="flex items-start gap-2.5 p-3">
        <span className="flex h-[34px] w-[34px] shrink-0 items-center justify-center rounded-full bg-sunken text-faint">
          <Icon.Globe size={15} {...ICON} />
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate font-mono text-sm font-medium text-ink">
            {row.host}:{row.port}
          </p>
          <div className="mt-1 flex flex-wrap items-center gap-1">
            <Chip icon={<Icon.Globe size={10} {...ICON} />}>{row.kind}</Chip>
            {row.has_credentials && <Chip icon={<Icon.Secure size={10} {...ICON} />}>auth</Chip>}
            <Pill size="sm" kind="plain" dot tone={HEALTH_TONE[row.health] ?? "neutral"} value={row.health} />
          </div>
        </div>
      </div>
      <div className="grid grid-cols-2 gap-px border-y border-line bg-line">
        <Figure label="Accounts" value={row.accounts} />
        <Figure label="Fails" value={row.fail_count} tone={row.fail_count ? "bad" : undefined} />
      </div>
      <div className="flex items-center gap-1.5 px-3 py-2 text-xs text-muted">
        <span
          className={cx(
            "h-[7px] w-[7px] shrink-0 rounded-full",
            row.health === "ok" ? "bg-good" : row.health === "dead" ? "bg-bad" : "bg-faint",
          )}
        />
        {row.last_check_at ? (
          <span className="min-w-0 truncate">
            Checked <RelativeTime value={row.last_check_at} />
            {row.last_code && row.last_code !== "reachable" && (
              <span className="text-bad"> · {EXIT_REASON[row.last_code] ?? row.last_code}</span>
            )}
          </span>
        ) : (
          "Not checked yet"
        )}
      </div>
      <div className="mt-auto flex items-center gap-1.5 border-t border-line bg-sunken px-3 py-2">
        <Button size="sm" variant="ghost" onClick={onRemove}>
          <Icon.Delete size={11} {...ICON} />
          Remove
        </Button>
      </div>
    </section>
  );
}

/* ====================================================================== every exit in service */

/** Every exit in service — imported accounts' own and the saved ones — and whether it answers. */
export function ExitsPanel() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const proxies = useQuery({ queryKey: ["proxies"], queryFn: api.proxies });
  const rows = proxies.data ?? [];

  const check = useMutation({
    mutationFn: api.checkProxies,
    onSuccess: (checked) => {
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      const dead = checked.filter((row) => row.health === "dead").length;
      if (dead) toast.error("Exits are down", `${dead} of ${checked.length} did not answer.`);
      else toast.success("Exits checked", `${checked.length} answered.`);
    },
    onError: (error) => toast.error("Check failed", problemOf(error)?.detail),
  });

  const single = rows.length === 1 && (rows[0]?.accounts ?? 0) > 1;

  const columns: Column<ProxyRow>[] = [
    {
      key: "exit",
      header: "Exit",
      filter: "text",
      value: (row) => `${row.kind}://${row.host}:${row.port}`,
      render: (row) => (
        <span className="flex items-center gap-1.5">
          <span className="font-mono text-sm">
            {row.kind}://{row.host}:{row.port}
            {row.has_credentials && <span className="ml-1.5 text-faint">(auth)</span>}
          </span>
          {row.saved && (
            <Tooltip tip="Saved on this tab: offered in Change proxy, and kept while it carries no account.">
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
      header: "Health",
      width: "210px",
      filter: "select",
      value: (row) => row.health,
      render: (row) => (
        <Tooltip tip={row.last_detail ?? undefined}>
          <span className="flex items-center gap-1.5">
            <Pill value={row.health} kind="plain" dot tone={HEALTH_TONE[row.health] ?? "neutral"} />
            {/* Why, not just whether. A lapsed subscription and a vanished host both read
                "dead", and they need completely different fixes. */}
            {row.last_code && row.last_code !== "reachable" && (
              <span className="text-xs text-bad">{EXIT_REASON[row.last_code] ?? row.last_code}</span>
            )}
            {row.fail_count > 0 && (
              <span className="text-xs text-muted">{row.fail_count} fails</span>
            )}
          </span>
        </Tooltip>
      ),
    },
    {
      key: "accounts",
      header: "Accounts",
      width: "84px",
      align: "right",
      sortable: true,
      value: (row) => row.accounts,
    },
    {
      key: "checked",
      header: "Checked",
      width: "110px",
      sortable: true,
      value: (row) => row.last_check_at ?? "",
      render: (row) => (
        <span className="text-muted">
          <RelativeTime value={row.last_check_at} />
        </span>
      ),
    },
  ];

  return (
    <Panel
      title="Every exit in service"
      icon={<Icon.Globe size={13} {...ICON} />}
      hint="every imported account dials Telegram through one of these"
      bodyClassName="p-0"
      actions={
        <Button size="sm" loading={check.isPending} onClick={() => check.mutate()}>
          <Icon.Refresh size={11} {...ICON} />
          Check now
        </Button>
      }
      footer={
        single
          ? "One exit serves every account: if it fails, every offer fails at once."
          : undefined
      }
    >
      <DataTable
        id="exits"
        rows={rows}
        columns={columns}
        getKey={(row) => row.id}
        loading={proxies.isLoading}
        error={proxies.error}
        onRetry={() => proxies.refetch()}
        rowTone={(row) => (row.health === "dead" ? "bad" : undefined)}
        dense
        empty={
          <EmptyState
            title="No exits in service"
            hint="Imported accounts carry their own exit in the sidecar file; saved proxies appear here too."
            icon={<Icon.Globe size={16} {...ICON} />}
            compact
          />
        }
      />
    </Panel>
  );
}
