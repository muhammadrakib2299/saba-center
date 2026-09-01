/**
 * Settings — safety, exits, scheduled work and backups. The machinery.
 *
 * Tabbed rather than stacked. As one column this was the longest screen in the app and the
 * backup button lived below three scrolls; as tabs every section fits the window and the
 * operator picks the one they came for.
 *
 * **Your Telegram accounts now live on `features/profile/ProfilePage.tsx`.** They were
 * the first tab here, which put the app's one precondition — nothing reads a price or sends
 * an offer without a connected account — behind a click, beside backups and cron. Identity
 * is not machinery, so it got its own page.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";

import { api } from "../../api/client";
import type { JobRow, ProxyRow, TwoFactorSetup } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { useToast } from "../../components/toast";
import {
  Age,
  Button,
  Checkbox,
  ConfirmDialog,
  EmptyState,
  Grid,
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
  inputClass,
  problemOf,
  useTicker,
} from "../../components/ui";

/** What the exit answered, in words. `health` says whether to trust it; this says why. */
const EXIT_REASON: Record<string, string> = {
  auth_failed: "credentials rejected",
  refused: "refused",
  unreachable: "not answering",
  dns_failed: "will not resolve",
  no_proxy: "no proxy configured",
  unsupported: "unsupported type",
};

type Tab = "safety" | "security" | "exits" | "schedule" | "backup";
const TABS: Tab[] = ["safety", "security", "exits", "schedule", "backup"];

export function SettingsPage() {
  useTicker(30_000);
  const queryClient = useQueryClient();
  const toast = useToast();

  // The tab lives in the URL so the tour, the palette and a pasted link can open a
  // specific one.
  const [params, setParams] = useSearchParams();
  const tabParam = params.get("tab") as Tab | null;
  const tab: Tab = tabParam && TABS.includes(tabParam) ? tabParam : "safety";
  const setTab = (next: Tab) => {
    const search = new URLSearchParams(params);
    search.set("tab", next);
    setParams(search, { replace: true });
  };
  const [confirmBackup, setConfirmBackup] = useState(false);

  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });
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
      />

      <PageFill>
        <Panel fill bodyClassName="p-0" rise={1}>
          <Tabs
            value={tab}
            onChange={setTab}
            tabs={[
              { value: "safety", label: "Safety", icon: <Icon.Secure size={12} {...ICON} /> },
              { value: "security", label: "Security", icon: <Icon.Lock size={12} {...ICON} /> },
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
            {tab === "safety" && (
              <SafetyTab
                health={health.data}
                loading={health.isLoading}
                reconciliation={reconciliation.data}
              />
            )}

            {tab === "security" && <SecurityTab />}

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
                "flex items-start gap-2.5 rounded-[6px] px-3 py-2.5",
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
                    ? "No code path can sign an account out except a sale you confirmed — a hand-sale, or a live run whose buyer name you typed — and only for those accounts while they sell."
                    : "Settlement can sign accounts out. Every sale is irreversible."}
                </p>
              </div>
            </div>

            <p className="mt-2.5 text-[11.5px] leading-relaxed text-muted">
              There is nothing to switch. A confirmed sale opens the one-way door for its own accounts,
              one at a time, and shuts it again after each; nothing else can open it. Setting{" "}
              <code className="rounded bg-sunken px-1 font-mono text-[11px]">TGSELL_SAFE_MODE=false</code> in{" "}
              <code className="rounded bg-sunken px-1 font-mono text-[11px]">.env</code> removes the guard
              altogether and is never needed to sell.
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
              "font-semibold font-mono tabular-nums",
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
        <p className="mt-2 flex items-start gap-1.5 rounded-[6px] bg-warn-soft px-2.5 py-2 text-[11.5px] leading-relaxed text-warn">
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

/* ============================================================ security (2FA) */

function SecurityTab() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const status = useQuery({ queryKey: ["twofa"], queryFn: api.twofaStatus });
  const [setup, setSetup] = useState<TwoFactorSetup | null>(null);
  const [code, setCode] = useState("");
  const [confirmDisable, setConfirmDisable] = useState(false);

  const begin = useMutation({
    mutationFn: () => api.twofaSetup(),
    onSuccess: (result) => {
      setCode("");
      setSetup(result);
    },
    onError: (error) => toast.error("Could not start setup", problemOf(error)?.detail),
  });
  const confirm = useMutation({
    mutationFn: () => api.twofaConfirm(setup!.pending_id, code.trim()),
    onSuccess: () => {
      toast.success("Two-factor is on", "You will be asked for a code the next time you unlock.");
      setSetup(null);
      setCode("");
      queryClient.invalidateQueries({ queryKey: ["twofa"] });
      queryClient.invalidateQueries({ queryKey: ["session"] });
    },
    onError: (error) => toast.error("That code did not match", problemOf(error)?.detail),
  });
  const disable = useMutation({
    mutationFn: () => api.twofaDisable(),
    onSuccess: () => {
      toast.success("Two-factor is off", "Unlock is back to the passphrase alone.");
      setConfirmDisable(false);
      queryClient.invalidateQueries({ queryKey: ["twofa"] });
      queryClient.invalidateQueries({ queryKey: ["session"] });
    },
    onError: (error) => toast.error("Could not turn it off", problemOf(error)?.detail),
  });

  const enrolled = status.data?.enrolled;

  return (
    <Panel title="Two-factor authentication" icon={<Icon.Lock size={13} {...ICON} />} rise={1}>
      <p className="text-[12.5px] leading-relaxed text-muted">
        Adds a second step after your passphrase: a 6-digit code from an authenticator app
        (Google Authenticator, Authy, 1Password). Someone who learns your passphrase still cannot
        open the app without your phone.
      </p>

      {status.isLoading ? (
        <SkeletonText lines={3} />
      ) : enrolled && !setup ? (
        <div className="mt-4 flex items-center gap-2.5 rounded-[7px] bg-good-soft px-3.5 py-3">
          <Icon.Check size={16} {...ICON} className="shrink-0 text-good" />
          <div className="min-w-0 flex-1">
            <p className="text-[13px] font-semibold text-good">On</p>
            <p className="text-[11.5px] text-muted">
              {status.data?.recovery_codes_left ?? "\u2014"} recovery code
              {status.data?.recovery_codes_left === 1 ? "" : "s"} left.
            </p>
          </div>
          <Button variant="ghost" onClick={() => setConfirmDisable(true)}>
            Turn off
          </Button>
        </div>
      ) : setup ? (
        <Enrolling
          setup={setup}
          code={code}
          onCode={setCode}
          confirming={confirm.isPending}
          onConfirm={() => confirm.mutate()}
          onCancel={() => setSetup(null)}
        />
      ) : (
        <div className="mt-4">
          <Button variant="primary" loading={begin.isPending} onClick={() => begin.mutate()}>
            <Icon.Lock size={13} {...ICON} />
            Set up two-factor
          </Button>
        </div>
      )}

      {confirmDisable && (
        <ConfirmDialog
          title="Turn off two-factor?"
          tone="danger"
          icon={<Icon.Lock size={16} {...ICON} />}
          body="Unlocking will go back to the passphrase alone. You can set it up again at any time."
          confirmLabel="Turn off"
          cancelLabel="Keep it on"
          loading={disable.isPending}
          onConfirm={() => disable.mutate()}
          onCancel={() => setConfirmDisable(false)}
        />
      )}
    </Panel>
  );
}

function Enrolling({
  setup,
  code,
  onCode,
  confirming,
  onConfirm,
  onCancel,
}: {
  setup: TwoFactorSetup;
  code: string;
  onCode: (next: string) => void;
  confirming: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const [savedCodes, setSavedCodes] = useState(false);
  return (
    <div className="mt-4 space-y-4">
      <ol className="space-y-4">
        <li>
          <p className="text-[12.5px] font-semibold text-ink">
            1 &middot; Scan this in your authenticator app
          </p>
          <div className="mt-2 flex flex-wrap items-start gap-4">
            <div
              className="shrink-0 rounded-[8px] border border-line bg-white p-2"
              // The QR is a self-contained SVG string from the server \u2014 no external fetch.
              dangerouslySetInnerHTML={{ __html: setup.qr_svg }}
            />
            <div className="min-w-0 flex-1">
              <p className="text-[11.5px] text-muted">Can't scan? Enter this key by hand:</p>
              <code className="mt-1 block break-all rounded bg-sunken px-2 py-1.5 font-mono text-[12px] text-ink">
                {setup.secret}
              </code>
            </div>
          </div>
        </li>

        <li>
          <p className="text-[12.5px] font-semibold text-ink">2 &middot; Save your recovery codes</p>
          <p className="text-[11.5px] text-muted">
            Use one of these to get in if you lose your phone. Each works once. This is the only
            time they are shown.
          </p>
          <div className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 rounded-[7px] border border-line bg-sunken px-3 py-2.5 font-mono text-[12.5px] text-ink">
            {setup.recovery_codes.map((rc: string) => (
              <span key={rc} className="font-mono tabular-nums">
                {rc}
              </span>
            ))}
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="ghost"
              onClick={() =>
                void navigator.clipboard
                  ?.writeText(setup.recovery_codes.join("\n"))
                  .catch(() => undefined)
              }
            >
              <Icon.Copy size={11} {...ICON} />
              Copy
            </Button>
            <Checkbox checked={savedCodes} onChange={setSavedCodes} label="I have saved these codes" />
          </div>
        </li>

        <li>
          <p className="text-[12.5px] font-semibold text-ink">3 &middot; Enter the code to confirm</p>
          <form
            className="mt-2 flex flex-wrap items-end gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              if (savedCodes && code.trim().length >= 6) onConfirm();
            }}
          >
            <input
              inputMode="numeric"
              autoComplete="one-time-code"
              placeholder="123456"
              className={cx(
                inputClass,
                "h-[38px] w-[140px] text-center font-mono text-[15px] tracking-[0.3em]",
              )}
              value={code}
              onChange={(event) => onCode(event.target.value)}
            />
            <Button
              variant="primary"
              type="submit"
              loading={confirming}
              disabled={!savedCodes || code.trim().length < 6}
            >
              Turn on
            </Button>
            <Button variant="ghost" type="button" onClick={onCancel}>
              Cancel
            </Button>
          </form>
          {!savedCodes && (
            <p className="mt-1.5 text-[11px] text-warn">Save your recovery codes first.</p>
          )}
        </li>
      </ol>
    </div>
  );
}

