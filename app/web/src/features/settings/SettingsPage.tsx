/**
 * Settings — Site Settings, lanes and scheduled work.
 *
 * **API keys left on 2026-11-19 for a page of its own** (`/api-keys`, `ApiKeysPage.tsx`), at
 * the owner's word: "separate this page, because of maximum times we need to use API's to
 * real time connect the desktop app". A key is how another program -- the desktop app among
 * them -- is let in, and that is reached for every day, not configured once. `?tab=keys`
 * follows it there.
 *
 * Three tabs where there were five. Safety, Security and Backup were separate pages, which
 * split one question — *is this machine in a state worth trusting?* — across three screens and
 * made the operator hold two of the answers in their head while reading the third. They are
 * now sections of a single **Site Settings** page (`SiteSettings.tsx`), and the values on it
 * are real settings rather than a readout of what a `.env` file happened to say at startup.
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
import { Navigate, useSearchParams } from "react-router-dom";

import { api } from "../../api/client";
import type { JobRow } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { useToast } from "../../components/toast";
import { Tooltip } from "../../components/tooltip";
import {
  Age,
  Banner,
  Button,
  ConfirmDialog,
  Page,
  PageFill,
  PageHeader,
  Panel,
  Tabs,
  cx,
  problemOf,
  useTicker,
} from "../../components/ui";
import { CleanupPanel } from "./Cleanup";
import { LanesTab } from "./Lanes";
import { SiteSettingsTab } from "./SiteSettings";
import { duration } from "../../components/format";
import { useCan, useOnAServer } from "../account/session";
import { AiSettingsTab } from "../ai/AiSettingsTab";

type Tab = "site" | "lanes" | "schedule" | "ai";
const TABS: Tab[] = ["site", "lanes", "schedule", "ai"];

/** The three tabs folded into Site Settings, so an old link still lands somewhere real. */
const MOVED: Record<string, Tab> = { safety: "site", security: "site", backup: "site" };

/** *Exits* left this page for Activity (§219), and Activity for *Connects → Proxy* (todo.md
 *  §5). `?tab=exits` follows it straight there rather than landing on Site Settings: an old
 *  link that goes somewhere plausible but wrong is worse than one that goes nowhere. */
const RELOCATED: Record<string, string> = { exits: "/profile?tab=proxy", keys: "/api-keys" };

export function SettingsPage() {
  useTicker(30_000);
  const queryClient = useQueryClient();
  const toast = useToast();

  // The tab lives in the URL so the tour, the palette and a pasted link can open a
  // specific one.
  const [params, setParams] = useSearchParams();
  const raw = params.get("tab") ?? "";
  const relocated = RELOCATED[raw];
  const tab: Tab = TABS.includes(raw as Tab) ? (raw as Tab) : (MOVED[raw] ?? "site");
  const setTab = (next: Tab) => {
    const search = new URLSearchParams(params);
    search.set("tab", next);
    setParams(search, { replace: true });
  };
  const [confirmBackup, setConfirmBackup] = useState(false);
  const onAServer = useOnAServer();
  const { can } = useCan();
  // AI is the site's, and its keys the owner's (D221).
  const showAi = onAServer && can("ai.manage");

  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs, refetchInterval: 60_000 });
  // Only for the tab's own badge, so the count is there before the tab is opened. The panel
  // polls at its own much faster pace once it is on screen.
  const lanes = useQuery({ queryKey: ["lanes"], queryFn: api.lanes, refetchInterval: 30_000 });
  // The folder is a setting now (it can be a second disk), so it is asked, not assumed.
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 30_000 });
  const backupsDir = health.data?.backups_dir || "the backup folder";

  const backup = useMutation({
    mutationFn: api.backup,
    onSuccess: () => {
      setConfirmBackup(false);
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      queryClient.invalidateQueries({ queryKey: ["backups"] });
      toast.success("Backup queued", `It lands in ${backupsDir} when the worker picks it up.`);
    },
    onError: (error) => toast.error("Backup failed", problemOf(error)?.detail),
  });

  // A newer Saba Center that this PC's server downloaded and checked (the owner, 2026-11-29).
  // The window installs it on *Restart to update*, or when the app is next closed. This PC's
  // server only: the copy on a server never updates itself, and is not asked.
  const update = useQuery({
    queryKey: ["update"],
    queryFn: api.updateState,
    refetchInterval: 60_000,
    enabled: !onAServer,
  });
  const install = useMutation({
    mutationFn: api.installUpdate,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["update"] });
      toast.success(
        "Restarting to update",
        "Saba Center closes, installs the new version and opens it again. Your data is kept.",
      );
    },
    onError: (error) => toast.error("Not restarted", problemOf(error)?.detail),
  });

  const overdue = (jobs.data ?? []).filter((job) => job.due).length;
  // A lane running narrower than it was configured for is the one thing here worth a badge:
  // it is the queue quietly doing less than the operator asked, which is invisible otherwise.
  const held = (lanes.data?.lanes ?? []).filter((row) => row.note).length;

  // An old `?tab=exits` follows the page it names rather than landing on Site Settings.
  if (relocated) return <Navigate to={relocated} replace />;

  return (
    <Page>
      <PageHeader
        title="App settings"
      />

      {update.data?.ready && (
        <Banner
          tone="info"
          icon={<Icon.Refresh size={13} {...ICON} />}
          action={
            <Button
              size="sm"
              variant="ghost"
              loading={install.isPending}
              disabled={install.isPending || update.data.install === true}
              onClick={() => install.mutate()}
            >
              {update.data.install ? "Restarting…" : "Restart to update"}
            </Button>
          }
        >
          Saba Center {update.data.version} is ready. It installs when you restart, or the next time
          you close the app. Your data is kept.
        </Banner>
      )}

      <PageFill flush className="flex flex-col flex-1 min-h-0">
        <Panel fill flush bodyClassName="p-0" className="flex min-h-0 flex-1 flex-col">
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
                value: "schedule",
                label: "Scheduled work",
                icon: <Icon.Clock size={12} {...ICON} />,
                count: overdue,
              },
              ...(showAi
                ? [{ value: "ai" as const, label: "AI", icon: <Icon.Assistant size={12} {...ICON} /> }]
                : []),
            ]}
          />

            <div className="scroll-area min-h-0 flex-1 p-3 sm:p-4">
              {tab === "site" && (
                <SiteSettingsTab
                  onBackup={() => setConfirmBackup(true)}
                  backupPending={backup.isPending}
                />
              )}

              {tab === "lanes" && <LanesTab />}

              {tab === "ai" && showAi && <AiSettingsTab />}

              {tab === "schedule" && (
                <>
                  <ScheduleTab
                    rows={jobs.data ?? []}
                    loading={jobs.isLoading}
                    error={jobs.error}
                    onRetry={() => jobs.refetch()}
                  />
                  {/* What the weekly clean-up of sold accounts did, and the way back (5c-3). */}
                  <div className="mt-3">
                    <CleanupPanel />
                  </div>
                </>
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
              A consistent database snapshot, a vault archive and the key file that opens them
              are written into{" "}
              <code className="rounded bg-sunken px-1 font-mono text-sm">{backupsDir}</code>.
              <span className="mt-2 block text-muted">
                Both are encrypted, and the three files open with the recovery key or an owner's
                password, here or on another machine.
                Together they are a full copy of every credential you hold —{" "}
                {onAServer
                  ? "keep a copy of the folder off the server, and guard it as you guard the server."
                  : "keep a copy of the folder on another disk, and guard it as you guard this PC."}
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
        <span className="flex items-center gap-1.5 font-mono text-sm">
          <span
            className={cx(
              "h-[6px] w-[6px] shrink-0 rounded-full",
              !row.enabled ? "bg-faint" : row.due ? "bg-warn" : "bg-good",
            )}
          />
          {row.kind}
          {!row.enabled && <span className="text-2xs text-faint">switched off</span>}
        </span>
      ),
    },
    {
      key: "description",
      header: "What it does",
      // The one column with a sentence in it takes the width the others leave. Without this
      // it was given a default and the spare room went to an empty spacer: every description
      // wrapped two words to a line beside half a screen of nothing.
      grow: true,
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
      render: (row) => <span className="text-muted">{duration(row.every_seconds)}</span>,
    },
    {
      key: "last",
      header: "Last run",
      width: "92px",
      align: "right",
      sortable: true,
      value: (row) => row.age_seconds ?? Number.MAX_SAFE_INTEGER,
      render: (row) =>
        !row.enabled ? (
          // Its age is not a fault while it is off; the Site Settings switch says why.
          <span className="text-faint">off</span>
        ) : row.failing ? (
          // The clock below is when it was *queued*. A job that gives up every time kept a
          // fresh one, in green (review W6); what its task said is the fact.
          <Tooltip
            tip={
              (row.last_error ? `It gave up: ${row.last_error}` : "Its last run gave up.") +
              (row.last_ok_at
                ? ` It last worked ${new Date(row.last_ok_at).toLocaleString()}.`
                : " It has not worked since the app has a record of it.") +
              " Settings → Lanes lists the task."
            }
          >
            <span className="font-semibold text-bad">failed</span>
          </Tooltip>
        ) : row.last_run ? (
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

  const overdue = rows.filter((row) => row.enabled && row.due).length;
  const off = rows.filter((row) => !row.enabled).length;
  const failed = rows.filter((row) => row.enabled && row.failing).length;

  return (
    <Panel
      title="Scheduled work"
      icon={<Icon.Clock size={13} {...ICON} />}
      hint="the worker runs these on a timer"
      bodyClassName="p-0"
      footer={
        (overdue > 0 ? `${overdue} overdue — is the worker running?` : "Everything has run on time.") +
        (failed > 0 ? ` ${failed} failed ${failed === 1 ? "its" : "their"} last run.` : "") +
        (off > 0 ? ` ${off} switched off in Site Settings.` : "")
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
        rowTone={(row) => (row.enabled && row.failing ? "bad" : row.due ? "warn" : undefined)}
        dense
      />
    </Panel>
  );
}

/* ====================================================================== backup */
