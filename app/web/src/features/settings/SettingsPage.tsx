/**
 * Settings — the accounts you sell *from*, then safety, exits, scheduled work and backups.
 *
 * Tabbed rather than stacked. As one column this was the longest screen in the app and the
 * backup button lived below three scrolls; as five tabs every section fits the window and
 * the operator picks the one they came for.
 *
 * Connected accounts come first because nothing else works without one: prices are read
 * through the operator's own Telegram, and so is every offer.
 */

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";

import { api } from "../../api/client";
import type { JobRow, ProxyRow, SellerRow } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { useToast } from "../../components/toast";
import {
  Age,
  Button,
  ConfirmDialog,
  EmptyState,
  Grid,
  Modal,
  Page,
  PageFill,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  Row,
  SkeletonText,
  Stat,
  Tabs,
  cx,
  problemOf,
  useTicker,
} from "../../components/ui";
import { ConnectAccountModal, DialogPicker } from "./ConnectAccount";

/** What the exit answered, in words. `health` says whether to trust it; this says why. */
const EXIT_REASON: Record<string, string> = {
  auth_failed: "credentials rejected",
  refused: "refused",
  unreachable: "not answering",
  dns_failed: "will not resolve",
  no_proxy: "no proxy configured",
  unsupported: "unsupported type",
};

type Tab = "accounts" | "safety" | "exits" | "schedule" | "backup";
const TABS: Tab[] = ["accounts", "safety", "exits", "schedule", "backup"];

export function SettingsPage() {
  useTicker(30_000);
  const queryClient = useQueryClient();
  const toast = useToast();

  // The tab lives in the URL so the tour, the palette and a pasted link can open a
  // specific one; `?connect=1` opens the connect flow straight away.
  const [params, setParams] = useSearchParams();
  const tabParam = params.get("tab") as Tab | null;
  const tab: Tab = tabParam && TABS.includes(tabParam) ? tabParam : "accounts";
  const setTab = (next: Tab) => {
    const search = new URLSearchParams(params);
    search.set("tab", next);
    setParams(search, { replace: true });
  };
  const [connecting, setConnecting] = useState(false);
  useEffect(() => {
    if (params.get("connect") === "1") {
      setConnecting(true);
      const search = new URLSearchParams(params);
      search.delete("connect");
      setParams(search, { replace: true });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params.get("connect")]);
  const [browsing, setBrowsing] = useState<SellerRow | null>(null);
  const [disconnecting, setDisconnecting] = useState<SellerRow | null>(null);
  const [confirmBackup, setConfirmBackup] = useState(false);

  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });
  const sellers = useQuery({ queryKey: ["sellers"], queryFn: api.sellers });
  const proxies = useQuery({ queryKey: ["proxies"], queryFn: api.proxies });
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs, refetchInterval: 60_000 });
  const reconciliation = useQuery({ queryKey: ["reconciliation"], queryFn: api.reconciliation });

  const check = useMutation({
    mutationFn: api.checkProxies,
    onSuccess: (rows) => {
      queryClient.invalidateQueries({ queryKey: ["proxies"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      const dead = rows.filter((row) => row.health === "dead").length;
      if (dead) toast.error("Exits are down", `${dead} of ${rows.length} did not answer.`);
      else toast.success("Exits checked", `${rows.length} answered.`);
    },
    onError: (error) => toast.error("Check failed", problemOf(error)?.detail),
  });

  const backup = useMutation({
    mutationFn: api.backup,
    onSuccess: () => {
      setConfirmBackup(false);
      toast.success("Backup queued", "It lands in data/backups when the worker picks it up.");
    },
    onError: (error) => toast.error("Backup failed", problemOf(error)?.detail),
  });

  const disconnect = useMutation({
    mutationFn: (phone: string) => api.sellerDisconnect(phone),
    onSuccess: (_result, phone) => {
      queryClient.invalidateQueries({ queryKey: ["sellers"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      setDisconnecting(null);
      toast.success("Forgotten locally", `${phone} is no longer used. Telegram was not signed out.`);
    },
    onError: (error) => toast.error("Could not disconnect", problemOf(error)?.detail),
  });

  const deadExits = (proxies.data ?? []).filter((row) => row.health === "dead").length;
  const overdue = (jobs.data ?? []).filter((job) => job.due).length;

  return (
    <Page>
      <PageHeader
        title="Settings"
        icon={<Icon.Settings size={17} {...ICON} />}
        subtitle={
          health.data ? `v${health.data.version} · ${health.data.data_dir}` : "Reading status"
        }
        actions={
          <Button variant="primary" onClick={() => setConnecting(true)}>
            <Icon.Plus size={12} {...ICON} />
            Connect an account
          </Button>
        }
      />

      <PageFill>
        <Panel fill bodyClassName="p-0" rise={1}>
          <Tabs
            value={tab}
            onChange={setTab}
            tabs={[
              {
                value: "accounts",
                label: "Your accounts",
                icon: <Icon.Phone size={12} {...ICON} />,
                count: sellers.data?.length ?? 0,
              },
              { value: "safety", label: "Safety", icon: <Icon.Secure size={12} {...ICON} /> },
              {
                value: "exits",
                label: "Exits",
                icon: <Icon.Globe size={12} {...ICON} />,
                count: deadExits,
              },
              {
                value: "schedule",
                label: "Scheduled work",
                icon: <Icon.Clock size={12} {...ICON} />,
                count: overdue,
              },
              { value: "backup", label: "Backup", icon: <Icon.Download size={12} {...ICON} /> },
            ]}
          />

          <div className="scroll-area min-h-0 flex-1 p-3">
            {tab === "accounts" && (
              <AccountsTab
                sellers={sellers.data ?? []}
                loading={sellers.isLoading}
                error={sellers.error}
                onRetry={() => sellers.refetch()}
                onConnect={() => setConnecting(true)}
                onBrowse={setBrowsing}
                onDisconnect={setDisconnecting}
              />
            )}

            {tab === "safety" && (
              <SafetyTab
                health={health.data}
                loading={health.isLoading}
                reconciliation={reconciliation.data}
              />
            )}

            {tab === "exits" && (
              <ExitsTab
                rows={proxies.data ?? []}
                loading={proxies.isLoading}
                error={proxies.error}
                onRetry={() => proxies.refetch()}
                checking={check.isPending}
                onCheck={() => check.mutate()}
              />
            )}

            {tab === "schedule" && (
              <ScheduleTab
                rows={jobs.data ?? []}
                loading={jobs.isLoading}
                error={jobs.error}
                onRetry={() => jobs.refetch()}
              />
            )}

            {tab === "backup" && (
              <BackupTab
                onBackup={() => setConfirmBackup(true)}
                pending={backup.isPending}
                dataDir={health.data?.data_dir}
              />
            )}
          </div>
        </Panel>
      </PageFill>

      {connecting && <ConnectAccountModal onClose={() => setConnecting(false)} />}

      {browsing && (
        <Modal
          title={browsing.label || browsing.phone_masked}
          subtitle="Bots, channels and groups this account can reach. Add a bot as a buyer, or attach a channel as a buyer's price feed."
          icon={<Icon.Link size={16} {...ICON} />}
          width="lg"
          onClose={() => setBrowsing(null)}
          footer={<Button onClick={() => setBrowsing(null)}>Close</Button>}
        >
          <DialogPicker phone={browsing.phone} />
        </Modal>
      )}

      {disconnecting && (
        <ConfirmDialog
          title="Disconnect this account?"
          tone="danger"
          icon={<Icon.Phone size={16} {...ICON} />}
          body={
            <>
              {disconnecting.label || disconnecting.phone_masked} will no longer be used to read
              prices or send offers.
              <span className="mt-2 block text-muted">
                The Telegram session is <strong className="font-semibold text-ink">not</strong>{" "}
                revoked. Signing an account out is what completes a sale, so it never happens by
                accident here.
              </span>
            </>
          }
          confirmLabel="Disconnect"
          cancelLabel="Keep it"
          loading={disconnect.isPending}
          onConfirm={() => disconnect.mutate(disconnecting.phone)}
          onCancel={() => setDisconnecting(null)}
        />
      )}

      {confirmBackup && (
        <ConfirmDialog
          title="Write a backup now?"
          icon={<Icon.Download size={16} {...ICON} />}
          body={
            <>
              A consistent database snapshot and a vault archive are written into{" "}
              <code className="rounded bg-sunken px-1 font-mono text-[11.5px]">data/backups</code>.
              <span className="mt-2 block text-muted">
                The result is a full copy of every credential you hold. Encrypt it or move it off
                this machine.
              </span>
            </>
          }
          confirmLabel="Back up"
          loading={backup.isPending}
          onConfirm={() => backup.mutate()}
          onCancel={() => setConfirmBackup(false)}
        />
      )}
    </Page>
  );
}

/* ==================================================================== accounts */

function AccountsTab({
  sellers,
  loading,
  error,
  onRetry,
  onConnect,
  onBrowse,
  onDisconnect,
}: {
  sellers: SellerRow[];
  loading: boolean;
  error: unknown;
  onRetry: () => void;
  onConnect: () => void;
  onBrowse: (row: SellerRow) => void;
  onDisconnect: (row: SellerRow) => void;
}) {
  const connected = sellers.filter((row) => row.authorized).length;
  return (
    <Panel
      title="Your Telegram accounts"
      tourId="settings-accounts"
      icon={<Icon.Phone size={13} {...ICON} />}
      hint={
        sellers.length
          ? `${connected} connected of ${sellers.length} known`
          : "prices and offers both go through these"
      }
      loading={loading}
      error={error}
      onRetry={onRetry}
      skeleton={<SkeletonText lines={3} />}
      bodyClassName="p-0"
      actions={
        <Button size="sm" onClick={onConnect}>
          <Icon.Plus size={11} {...ICON} />
          Connect
        </Button>
      }
      footer="Disconnecting forgets the account here. It does not sign it out of Telegram — that is reserved for inventory, where signing out is what completes a sale."
    >
      {sellers.length === 0 ? (
        <EmptyState
          title="No account is connected"
          hint="The app reads live prices and sends offers through your own Telegram account. Connect one to start."
          icon={<Icon.Phone size={16} {...ICON} />}
          action={
            <Button size="sm" variant="primary" onClick={onConnect}>
              <Icon.Plus size={11} {...ICON} />
              Connect an account
            </Button>
          }
        />
      ) : (
        <ul>
          {sellers.map((seller) => (
            <li
              key={seller.phone}
              className="row-hover flex items-center gap-3 border-b border-line px-3 py-2 last:border-0"
            >
              {/* Disconnecting is a decision, not a fault: it gets a neutral mark.
                  The alarm colour is reserved for an account that should be working
                  and is not. */}
              <span
                className={cx(
                  "flex h-7 w-7 shrink-0 items-center justify-center rounded-full",
                  seller.authorized
                    ? "bg-good-soft text-good"
                    : "bg-neutral-soft text-neutral",
                )}
              >
                {seller.authorized ? (
                  <Icon.Check size={13} {...ICON} />
                ) : (
                  <Icon.LogOut size={13} {...ICON} />
                )}
              </span>

              <div className="min-w-0 flex-1">
                <p className="flex items-center gap-1.5 truncate text-[12.5px] font-medium text-ink">
                  {seller.label || seller.phone_masked}
                  {seller.username && (
                    <span className="font-normal text-muted">@{seller.username}</span>
                  )}
                  {!seller.authorized ? (
                    <Pill value="disconnected" kind="plain" tone="neutral" />
                  ) : (
                    !seller.active && <Pill value="paused" kind="plain" tone="neutral" />
                  )}
                </p>
                <p className="truncate font-mono text-[10.5px] text-faint">
                  {seller.phone_masked}
                  {seller.telegram_user_id ? ` · id ${seller.telegram_user_id}` : ""}
                </p>
              </div>

              <span className="hidden shrink-0 text-[11px] text-muted sm:block">
                checked <RelativeTime value={seller.last_check_at} />
              </span>

              {seller.authorized ? (
                <Button size="sm" onClick={() => onBrowse(seller)}>
                  <Icon.Link size={11} {...ICON} />
                  Bots &amp; channels
                </Button>
              ) : (
                <Button size="sm" onClick={onConnect}>
                  <Icon.Refresh size={11} {...ICON} />
                  Reconnect
                </Button>
              )}
              <Button
                size="sm"
                variant="ghost"
                className="hover:text-bad"
                onClick={() => onDisconnect(seller)}
                title="Disconnect"
              >
                <Icon.Delete size={12} {...ICON} />
              </Button>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

/* ====================================================================== safety */

function SafetyTab({
  health,
  loading,
  reconciliation,
}: {
  health: { safe_mode: boolean; version: string; data_dir: string; accounts: number; pending_tasks: number; worker_running: boolean } | undefined;
  loading: boolean;
  reconciliation:
    | { sold_but_not_signed_out: number[]; signed_out_without_a_sale: number[]; needs_attention: number[] }
    | undefined;
}) {
  return (
    <Grid cols={2}>
      <Panel title="Safety" icon={<Icon.Secure size={13} {...ICON} />} loading={loading} rise={1} tourId="settings-safety">
        {health && (
          <>
            <div
              className={cx(
                "flex items-start gap-2.5 rounded-[8px] px-3 py-2.5",
                health.safe_mode ? "bg-good-soft" : "bg-bad-soft",
              )}
            >
              <span className={health.safe_mode ? "text-good" : "text-bad"}>
                {health.safe_mode ? (
                  <Icon.Secure size={15} {...ICON} />
                ) : (
                  <Icon.Insecure size={15} {...ICON} />
                )}
              </span>
              <div>
                <p
                  className={cx(
                    "text-[12.5px] font-semibold",
                    health.safe_mode ? "text-good" : "text-bad",
                  )}
                >
                  Safe mode is {health.safe_mode ? "ON" : "OFF"}
                </p>
                <p
                  className={cx(
                    "mt-0.5 text-[11.5px] leading-relaxed",
                    health.safe_mode ? "text-good" : "text-bad",
                  )}
                >
                  {health.safe_mode
                    ? "No code path can sign an account out. Turn it off deliberately, per session, when you are ready to sell live."
                    : "Settlement can sign accounts out. Every sale is irreversible."}
                </p>
              </div>
            </div>

            <p className="mt-2.5 text-[11.5px] leading-relaxed text-muted">
              Safe mode is decided when the app starts:{" "}
              <code className="rounded bg-sunken px-1 font-mono text-[11px]">TGSELL_SAFE_MODE=false</code> in{" "}
              <code className="rounded bg-sunken px-1 font-mono text-[11px]">.env</code>, then restart. Keeping it
              out of the UI is deliberate — a live run should never be one accidental click away from a dry one.
            </p>

            <div className="mt-2.5">
              <Row label="Version">
                <span className="font-mono">{health.version}</span>
              </Row>
              <Row label="Data directory">
                <span className="font-mono text-[11px]">{health.data_dir}</span>
              </Row>
              <Row label="Accounts held">{health.accounts}</Row>
              <Row label="Worker">
                <span className={health.worker_running ? "text-good" : "text-bad"}>
                  {health.worker_running ? "running" : "stopped"}
                </span>
              </Row>
              <Row label="Queue">{health.pending_tasks} pending</Row>
            </div>
          </>
        )}
      </Panel>

      <Panel
        title="Reconciliation"
        icon={<Icon.Activity size={13} {...ICON} />}
        hint="what the books and the accounts disagree about"
        rise={2}
      >
        {reconciliation ? (
          <div className="space-y-2">
            <Discrepancy
              label="Sold but not signed out"
              ids={reconciliation.sold_but_not_signed_out}
              hint="The money is recorded; the door can still be walked back through."
              action="Finish the sign-out"
            />
            <Discrepancy
              label="Signed out without a sale"
              ids={reconciliation.signed_out_without_a_sale}
              hint="This should always be empty. An account was destroyed and nothing was paid for it."
              alarming
            />
            <Discrepancy
              label="Needs attention"
              ids={reconciliation.needs_attention}
              hint="Flagged during a run and not yet resolved."
            />
          </div>
        ) : (
          <SkeletonText lines={3} />
        )}
      </Panel>
    </Grid>
  );
}

function Discrepancy({
  label,
  ids,
  hint,
  alarming,
  action,
}: {
  label: string;
  ids: number[];
  hint?: string;
  alarming?: boolean;
  /** When set, each offer gets a button that resumes its settlement. */
  action?: string;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const tone = ids.length === 0 ? "good" : alarming ? "bad" : "warn";

  const settle = useMutation({
    mutationFn: (offerId: number) => api.settleOffer(offerId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["reconciliation"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      toast.success(
        "Sign-out queued",
        "Settlement resumes at the archive step. It is idempotent — it never signs out twice or writes a second sale.",
      );
    },
    onError: (error) => toast.error("Could not resume that", problemOf(error)?.detail),
  });
  return (
    <div className="flex items-start gap-2.5">
      <span
        className={cx(
          "mt-1 h-[6px] w-[6px] shrink-0 rounded-full",
          tone === "good" ? "bg-good" : tone === "bad" ? "bg-bad" : "bg-warn",
        )}
      />
      <div className="min-w-0 flex-1">
        <p className="flex items-baseline justify-between gap-3 text-[12px]">
          <span className="text-ink">{label}</span>
          <span
            className={cx(
              "font-semibold tabular-nums",
              tone === "good" ? "text-good" : tone === "bad" ? "text-bad" : "text-warn",
            )}
          >
            {ids.length}
          </span>
        </p>
        {hint && ids.length > 0 && (
          <p className="mt-0.5 text-[11px] leading-snug text-muted">{hint}</p>
        )}
        {action && ids.length > 0 && (
          <div className="mt-1.5 flex flex-wrap gap-1.5">
            {ids.slice(0, 12).map((offerId) => (
              <Button
                key={offerId}
                size="sm"
                variant="ghost"
                loading={settle.isPending && settle.variables === offerId}
                onClick={() => settle.mutate(offerId)}
              >
                {action} #{offerId}
              </Button>
            ))}
            {ids.length > 12 && (
              <span className="self-center text-[11px] text-faint">
                and {ids.length - 12} more
              </span>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

/* ======================================================================= exits */

function ExitsTab({
  rows,
  loading,
  error,
  onRetry,
  checking,
  onCheck,
}: {
  rows: ProxyRow[];
  loading: boolean;
  error: unknown;
  onRetry: () => void;
  checking: boolean;
  onCheck: () => void;
}) {
  const single = rows.length === 1 && (rows[0]?.accounts ?? 0) > 1;

  const columns: Column<ProxyRow>[] = [
    {
      key: "exit",
      header: "Exit",
      filter: "text",
      value: (row) => `${row.kind}://${row.host}:${row.port}`,
      render: (row) => (
        <span className="font-mono text-[11.5px]">
          {row.kind}://{row.host}:{row.port}
          {row.has_credentials && <span className="ml-1.5 text-faint">(auth)</span>}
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
        <span className="flex items-center gap-1.5" title={row.last_detail ?? undefined}>
          <Pill
            value={row.health}
            kind="plain"
            dot
            tone={
              row.health === "ok"
                ? "good"
                : row.health === "degraded"
                  ? "warn"
                  : row.health === "dead"
                    ? "bad"
                    : "neutral"
            }
          />
          {/* Why, not just whether. A lapsed subscription and a vanished host both read
              "dead", and they need completely different fixes. */}
          {row.last_code && row.last_code !== "reachable" && (
            <span className="text-[11px] text-bad">{EXIT_REASON[row.last_code] ?? row.last_code}</span>
          )}
          {row.fail_count > 0 && (
            <span className="text-[11px] text-muted">{row.fail_count} fails</span>
          )}
        </span>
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
      title="Exits"
      icon={<Icon.Globe size={13} {...ICON} />}
      hint="every Telegram connection leaves through one of these"
      bodyClassName="p-0"
      rise={1}
      actions={
        <Button size="sm" loading={checking} onClick={onCheck}>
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
        loading={loading}
        error={error}
        onRetry={onRetry}
        rowTone={(row) => (row.health === "dead" ? "bad" : undefined)}
        dense
        empty={
          <EmptyState
            title="No proxies configured"
            hint="Imported accounts carry their own exit in the sidecar file."
            icon={<Icon.Globe size={16} {...ICON} />}
            compact
          />
        }
      />
    </Panel>
  );
}

/* ==================================================================== schedule */

function ScheduleTab({
  rows,
  loading,
  error,
  onRetry,
}: {
  rows: JobRow[];
  loading: boolean;
  error: unknown;
  onRetry: () => void;
}) {
  const columns: Column<JobRow>[] = [
    {
      key: "kind",
      header: "Job",
      width: "180px",
      filter: "text",
      value: (row) => row.kind,
      render: (row) => (
        <span className="flex items-center gap-1.5 font-mono text-[11.5px]">
          <span
            className={cx("h-[6px] w-[6px] shrink-0 rounded-full", row.due ? "bg-warn" : "bg-good")}
          />
          {row.kind}
        </span>
      ),
    },
    {
      key: "description",
      header: "What it does",
      value: (row) => row.description,
      render: (row) => <span className="text-muted">{row.description}</span>,
    },
    {
      key: "every",
      header: "Every",
      width: "72px",
      align: "right",
      sortable: true,
      value: (row) => row.every_seconds,
      render: (row) => <span className="text-muted">{formatEvery(row.every_seconds)}</span>,
    },
    {
      key: "last",
      header: "Last run",
      width: "92px",
      align: "right",
      sortable: true,
      value: (row) => row.age_seconds ?? Number.MAX_SAFE_INTEGER,
      render: (row) =>
        row.last_run ? (
          <Age
            seconds={row.age_seconds}
            warnAfter={row.every_seconds}
            badAfter={row.every_seconds * 3}
          />
        ) : (
          <span className="text-faint">never</span>
        ),
    },
  ];

  const overdue = rows.filter((row) => row.due).length;

  return (
    <Panel
      title="Scheduled work"
      icon={<Icon.Clock size={13} {...ICON} />}
      hint="the worker runs these on a timer"
      bodyClassName="p-0"
      rise={1}
      footer={
        overdue > 0 ? `${overdue} overdue — is the worker running?` : "Everything has run on time."
      }
    >
      <DataTable
        id="jobs"
        rows={rows}
        columns={columns}
        getKey={(row) => row.kind}
        loading={loading}
        error={error}
        onRetry={onRetry}
        rowTone={(row) => (row.due ? "warn" : undefined)}
        dense
      />
    </Panel>
  );
}

function formatEvery(seconds: number): string {
  if (seconds % 86400 === 0) return `${seconds / 86400}d`;
  if (seconds % 3600 === 0) return `${seconds / 3600}h`;
  if (seconds % 60 === 0) return `${seconds / 60}m`;
  return `${seconds}s`;
}

/* ====================================================================== backup */

function BackupTab({
  onBackup,
  pending,
  dataDir,
}: {
  onBackup: () => void;
  pending: boolean;
  dataDir?: string;
}) {
  return (
    <Grid cols={2}>
      <Panel title="Backup" icon={<Icon.Download size={13} {...ICON} />} rise={1}>
        <p className="text-[12px] leading-relaxed text-muted">
          Writes a consistent database snapshot and a vault archive into{" "}
          <code className="rounded bg-sunken px-1 py-0.5 font-mono text-[11px]">data/backups</code>.
        </p>
        <p className="mt-2 flex items-start gap-1.5 rounded-[7px] bg-warn-soft px-2.5 py-2 text-[11.5px] leading-relaxed text-warn">
          <Icon.Alert size={12} {...ICON} className="mt-px shrink-0" />
          The result is a full copy of every credential you hold. Encrypt it, or move it off this
          machine.
        </p>
        <Button variant="primary" className="mt-3" loading={pending} onClick={onBackup}>
          <Icon.Download size={12} {...ICON} />
          Back up now
        </Button>
      </Panel>

      <Panel title="Where things live" icon={<Icon.Info size={13} {...ICON} />} rise={2}>
        <Row label="Data directory">
          <span className="font-mono text-[11px]">{dataDir ?? "—"}</span>
        </Row>
        <Row label="Database">
          <span className="font-mono text-[11px]">app.db</span>
        </Row>
        <Row label="Vault">
          <span className="font-mono text-[11px]">vault/</span>
        </Row>
        <Row label="Backups">
          <span className="font-mono text-[11px]">backups/</span>
        </Row>
        <p className="mt-2.5 text-[11px] leading-relaxed text-muted">
          Every account keeps its own immutable directory under the vault, so no import,
          verification or purge can reach a neighbour's credentials.
        </p>
      </Panel>
    </Grid>
  );
}

export { Stat };
