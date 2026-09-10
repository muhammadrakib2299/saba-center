/**
 * Settings — Site Settings, exits and scheduled work.
 *
 * Three tabs where there were five. Safety, Security and Backup were separate pages, which
 * split one question — *is this machine in a state worth trusting?* — across three screens and
 * made the operator hold two of the answers in their head while reading the third. They are
 * now sections of a single **Site Settings** page (`SiteSettings.tsx`), and the values on it
 * are real settings rather than a readout of what `.env` happened to say at startup.
 *
 * `?tab=safety`, `?tab=security` and `?tab=backup` still work: a bookmark, a link in a note or
 * a step of the tour lands on Site Settings rather than on a tab that no longer exists.
 *
 * What stayed its own tab is what is not configuration. Exits and Scheduled work are *status*
 * — a table of things that answered or did not, and a list of clocks — and folding those into
 * a page of switches would have made it longer without making it clearer.
 *
 * **Your Telegram accounts live on `features/profile/ProfilePage.tsx`.** They were the first
 * tab here, which put the app's one precondition — nothing reads a price or sends an offer
 * without a connected account — behind a click, beside backups and cron. Identity is not
 * machinery, so it got its own page.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";

import { api } from "../../api/client";
import type { JobRow, ProxyRow } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { useToast } from "../../components/toast";
import {
  Age,
  Button,
  ConfirmDialog,
  EmptyState,
  Page,
  PageFill,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  Tabs,
  cx,
  problemOf,
  useTicker,
} from "../../components/ui";
import { ApiKeysTab } from "./ApiKeys";
import { LanesTab } from "./Lanes";
import { SiteSettingsTab } from "./SiteSettings";

/** What the exit answered, in words. `health` says whether to trust it; this says why. */
const EXIT_REASON: Record<string, string> = {
  auth_failed: "credentials rejected",
  refused: "refused",
  unreachable: "not answering",
  dns_failed: "will not resolve",
  no_proxy: "no proxy configured",
  unsupported: "unsupported type",
};

type Tab = "site" | "lanes" | "keys" | "exits" | "schedule";
const TABS: Tab[] = ["site", "lanes", "keys", "exits", "schedule"];

/** The three tabs folded into Site Settings, so an old link still lands somewhere real. */
const MOVED: Record<string, Tab> = { safety: "site", security: "site", backup: "site" };

export function SettingsPage() {
  useTicker(30_000);
  const queryClient = useQueryClient();
  const toast = useToast();

  // The tab lives in the URL so the tour, the palette and a pasted link can open a
  // specific one.
  const [params, setParams] = useSearchParams();
  const raw = params.get("tab") ?? "";
  const tab: Tab = TABS.includes(raw as Tab) ? (raw as Tab) : (MOVED[raw] ?? "site");
  const setTab = (next: Tab) => {
    const search = new URLSearchParams(params);
    search.set("tab", next);
    setParams(search, { replace: true });
  };
  const [confirmBackup, setConfirmBackup] = useState(false);

  const proxies = useQuery({ queryKey: ["proxies"], queryFn: api.proxies });
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs, refetchInterval: 60_000 });
  // Only for the tab's own badge, so the count is there before the tab is opened. The panel
  // polls at its own much faster pace once it is on screen.
  const lanes = useQuery({ queryKey: ["lanes"], queryFn: api.lanes, refetchInterval: 30_000 });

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
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      toast.success("Backup queued", "It lands in data/backups when the worker picks it up.");
    },
    onError: (error) => toast.error("Backup failed", problemOf(error)?.detail),
  });

  const deadExits = (proxies.data ?? []).filter((row) => row.health === "dead").length;
  const overdue = (jobs.data ?? []).filter((job) => job.due).length;
  // A lane running narrower than it was configured for is the one thing here worth a badge:
  // it is the queue quietly doing less than the operator asked, which is invisible otherwise.
  const held = (lanes.data?.lanes ?? []).filter((row) => row.note).length;

  return (
    <Page>
      <PageHeader
        title="Settings"
      />

      <PageFill>
        <Panel fill bodyClassName="p-0" rise={1}>
          <Tabs
            value={tab}
            onChange={setTab}
            tabs={[
              {
                value: "site",
                label: "Site Settings",
                icon: <Icon.Settings size={12} {...ICON} />,
              },
              {
                value: "lanes",
                label: "Lanes",
                icon: <Icon.Activity size={12} {...ICON} />,
                count: held,
              },
              {
                value: "keys",
                label: "API keys",
                icon: <Icon.Vault size={12} {...ICON} />,
              },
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
            ]}
          />

          <div className="scroll-area min-h-0 flex-1 p-3">
            {tab === "site" && (
              <SiteSettingsTab
                onBackup={() => setConfirmBackup(true)}
                backupPending={backup.isPending}
              />
            )}

            {tab === "lanes" && <LanesTab />}

            {tab === "keys" && <ApiKeysTab />}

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
