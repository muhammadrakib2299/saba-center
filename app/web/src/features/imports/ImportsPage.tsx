/**
 * Imports — take delivery, and know exactly what arrived.
 *
 * Three moments, in order:
 *
 * 1. **Preview.** The folder is scanned before anything is copied: numbers already held,
 *    half-pairs, files that cannot be read. The answer to "what will this do?" costs a
 *    second and no disk.
 * 2. **Import.** One pair at a time, each on its own transaction; duplicates are a normal
 *    outcome, never an error (**B1**). Nothing in the source folder is modified.
 * 3. **Scan.** Every new account is dialled to prove it still signs in, and its exit is
 *    checked. The report modal stays open and fills in as results land.
 */

import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";

import {
  api,
  type ImportPreview,
  type ImportExit,
  type ImportPreviewItem,
  type ImportProgress,
  type ImportReport,
  type ImportScan,
  type ImportSummary,
  type QuarantineItem,
} from "../../api/client";
import { countryName } from "../../components/countries";
import { Flag } from "../../components/flag";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { useToast } from "../../components/toast";
import {
  Button,
  Callout,
  EmptyState,
  Field,
  problemOf,
  Modal,
  Page,
  PageFill,
  PageHeader,
  Panel,
  Pill,
  Progress,
  RelativeTime,
  Segmented,
  Tabs,
  cx,
  downloadFile,
  inputClass,
  money,
  useTicker,
} from "../../components/ui";

/** A message for anything that can be thrown.
 *
 * `request()` only wraps *HTTP* failures in an `ApiError`; a connection reset rejects with
 * a plain `TypeError`, which has no `.problem`. Reading `problem.problem.detail` on one of
 * those threw during render and, with no boundary, blanked the whole app — on the page an
 * operator uses while the backend is busy copying files. */
function problemDetail(error: unknown): string {
  return (
    problemOf(error)?.detail ??
    (error instanceof Error ? error.message : "") ??
    "That did not work."
  );
}

/** Open an import's report, and say so when it cannot be opened. */
function useOpenReport(setReport: (report: ImportReport) => void) {
  const toast = useToast();
  return (importId: number) =>
    void api
      .importReport(importId)
      .then(setReport)
      .catch((error: unknown) =>
        toast.error("Could not open that report", problemDetail(error)),
      );
}

export function ImportsPage() {
  useTicker(60_000);
  const queryClient = useQueryClient();
  const toast = useToast();

  const [path, setPath] = useState("");
  const [note, setNote] = useState("");
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  // The exact text in the folder box when the preview was taken. `pathChanged` compares
  // against *this*, not against the server's resolved path — resolving turns "D:\x\\" into
  // "D:\x", which is not a change the operator made, and flipping the preview to "stale"
  // for a trailing slash on the main gate reads as a glitch.
  const [previewedInput, setPreviewedInput] = useState("");
  const [taskId, setTaskId] = useState<number | null>(null);
  const [report, setReport] = useState<ImportReport | null>(null);
  const [problem, setProblem] = useState<unknown>(null);
  const [tab, setTab] = useState<"history" | "quarantine">("history");
  const openReport = useOpenReport(setReport);

  const imports = useQuery({
    queryKey: ["imports"],
    queryFn: api.imports,
    // While any import row is still running, keep the history fresh so a run finished
    // behind the operator's back appears without a manual refresh.
    refetchInterval: (query) => (query.state.data?.some((row) => row.status === "running") ? 3000 : false),
  });
  const quarantine = useQuery({ queryKey: ["quarantine"], queryFn: () => api.quarantine(false) });
  // Refresh-recovery: unfinished runs and their live tasks, polled so a page loaded while
  // the worker was mid-import reconnects on its own.
  const activeImports = useQuery({
    queryKey: ["active-imports"],
    queryFn: api.activeImports,
    refetchInterval: 3000,
  });

  const scan = useMutation({
    mutationFn: (input: string) => api.importPreview(input),
    onSuccess: (result, input) => {
      setProblem(null);
      setPreview(result);
      setPreviewedInput(input.trim());
    },
    onError: (error) => {
      setPreview(null);
      setProblem(error);
    },
  });

  const start = useMutation({
    mutationFn: () =>
      api.startImport(path, note || undefined),
    onSuccess: (task) => {
      setProblem(null);
      setPreview(null);
      setTaskId(task.id);
      queryClient.invalidateQueries({ queryKey: ["active-imports"] });
    },
    onError: (error) => setProblem(error),
  });

  const cancel = useMutation({
    mutationFn: () => api.cancelTask(taskId as number),
    onSuccess: () => {
      toast.success("Cancelled", "The worker will not start this task.");
      ["imports", "active-imports", "task"].forEach((key) =>
        queryClient.invalidateQueries({ queryKey: [key] }),
      );
      setTaskId(null);
    },
    onError: (error) => toast.error("Could not cancel that", problemDetail(error)),
  });

  const retry = useMutation({
    mutationFn: () => api.retryTask(taskId as number),
    onSuccess: () => {
      toast.success("Queued again", "The worker will pick this task up.");
      ["imports", "active-imports", "task"].forEach((key) =>
        queryClient.invalidateQueries({ queryKey: [key] }),
      );
    },
    onError: (error) => toast.error("Could not retry that", problemDetail(error)),
  });

  // The import runs as a task; poll it until the report exists.
  const task = useQuery({
    queryKey: ["task", taskId],
    queryFn: () => api.task(taskId as number),
    enabled: taskId !== null,
    refetchInterval: (query) =>
      query.state.data && ["done", "failed", "dead"].includes(query.state.data.state) ? false : 700,
  });

  // Refresh-recovery: if the page loaded while an import was already running, the task id
  // was lost with the React state — find the live task and resume polling it.
  useEffect(() => {
    if (taskId !== null || report !== null) return;
    const live = activeImports.data?.find((item) => item.task_id !== null);
    if (live) setTaskId(live.task_id);
  }, [activeImports.data, taskId, report]);

  useEffect(() => {
    const finished = task.data;
    if (!finished || finished.state !== "done" || !finished.result?.import_id) return;
    void api
      .importReport(Number(finished.result.import_id))
      .catch((error: unknown) => {
        toast.error("The import finished, but its report could not be read", problemDetail(error));
        return null;
      })
      .then((loaded) => {
        if (!loaded) return;
        setReport(loaded);
        setTaskId(null);
        [
          "imports",
          "quarantine",
          "active-imports",
          "accounts",
          "account-stats",
          "notifications",
          "onboarding",
        ].forEach((key) => queryClient.invalidateQueries({ queryKey: [key] }));
        toast.success(
          "Import finished",
          `${loaded.imported} imported · ${loaded.duplicates_skipped} already held${loaded.quarantined ? ` · ${loaded.quarantined} quarantined` : ""}`,
        );
      });
  }, [task.data, queryClient, toast]);

  const running = taskId !== null && task.data?.state !== "done";
  // A queued import with the worker down would otherwise spin "Importing" forever with no
  // explanation. The worker is normally on; when it is not, say so instead of lying.
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });
  const stalledNoWorker =
    running && health.data?.worker_running === false && task.data?.state === "pending";
  const pathChanged = preview !== null && path.trim() !== previewedInput;

  const historyColumns: Column<ImportSummary>[] = [
    {
      key: "status",
      header: "",
      // A green COMPLETED stamp on every row is a column of noise: an import that finished
      // is the ordinary case, and the counts beside it already say how it went. What is worth
      // interrupting for is a run that failed or is still going, so only those say anything.
      width: "76px",
      sortable: true,
      value: (row) => row.status,
      render: (row) =>
        row.status === "completed" ? (
          <span className="text-faint">—</span>
        ) : (
          <Pill
            size="sm"
            kind="plain"
            value={row.status === "failed" ? "failed" : "running"}
            tone={row.status === "failed" ? "bad" : "neutral"}
          />
        ),
    },
    {
      key: "when",
      header: "When",
      width: "110px",
      sortable: true,
      value: (row) => row.started_at,
      render: (row) => (
        <span className="text-muted">
          <RelativeTime value={row.started_at} />
        </span>
      ),
    },
    {
      key: "source",
      header: "Source",
      filter: "text",
      ellipsis: true,
      // A full Windows path. Truncated to `D:\S...` before this, which named nothing.
      grow: true,
      width: "260px",
      value: (row) => row.source_path,
      render: (row) => (
        <span className="truncate" title={row.source_path}>
          <span className="font-mono text-[11px] text-ink">{row.source_path}</span>
          {row.operator_note && <span className="ml-2 text-faint">— {row.operator_note}</span>}
        </span>
      ),
    },
    {
      key: "found",
      header: "Taken in",
      title: "Pairs this import copied into the vault. Taking custody is not the same as being allowed to keep it — see Admitted.",
      width: "82px",
      align: "right",
      sortable: true,
      value: (row) => row.found_pairs,
    },
    {
      key: "imported",
      // Was "Imported", showing `row.imported` — what the import *did*, in green, for ever.
      //
      // Batch08 on 2026-09-01 imported 11 and was admitted 0: every session had been revoked,
      // and the health scan quarantined all eleven within two minutes. The row still read
      // "Imported 11" in green, which is the number an operator counts as stock gained, and
      // it sat directly above a row reading "Imported 2" that really had gained two. The
      // report modal one click away said "Taken in 11 · Admitted 0 · Refused by Telegram 11".
      //
      // Custody and admission are separate (**D41**); the row now says which it means.
      header: "Admitted",
      title: "Accounts from this import that Telegram accepted and are still in inventory. Counted now, not at import time.",
      width: "92px",
      align: "right",
      sortable: true,
      value: (row) => row.admitted,
      render: (row) => (
        <span className={row.admitted ? "font-semibold text-good" : "text-faint"}>
          {row.admitted}
        </span>
      ),
    },
    {
      key: "duplicates",
      header: "Already held",
      width: "104px",
      align: "right",
      sortable: true,
      value: (row) => row.duplicates_skipped,
      render: (row) => <span className="text-muted">{row.duplicates_skipped}</span>,
      hideBelow: "md",
    },
    {
      key: "quarantined",
      header: "Dead",
      // The live count, not the one frozen at import time. `row.quarantined` only ever knew
      // about pairs that were unreadable *while copying*; a session Telegram refuses is
      // quarantined minutes later by the health scan and never reached this column, which is
      // why Batch08 showed 0 beside eleven quarantined numbers.
      title: "Numbers from this delivery that are no good: refused by Telegram, or broken when they arrived. Counted now, not at import time.",
      width: "104px",
      align: "right",
      sortable: true,
      value: (row) => row.refused,
      render: (row) => (
        <span className={row.refused ? "font-semibold text-warn" : "text-faint"}>{row.refused}</span>
      ),
    },
    // "Resolved" was here — half-pairs completed by this import. It is 0 on essentially every
    // delivery (it needs a *previous* import to have left an orphan behind), so it was a column
    // of dashes. The report modal still counts it, where it belongs.
  ];

  const quarantineColumns: Column<QuarantineItem>[] = [
    {
      key: "reason",
      header: "Reason",
      width: "160px",
      filter: "select",
      value: (row) => row.reason,
      render: (row) => <Pill value={row.reason} kind="plain" tone="warn" />,
    },
    {
      key: "file",
      header: "File",
      filter: "text",
      ellipsis: true,
      value: (row) => row.filename,
      render: (row) => <span className="font-mono text-[11px]">{row.filename}</span>,
    },
    {
      key: "phone",
      header: "Number",
      width: "132px",
      value: (row) => row.phone_masked ?? "",
      render: (row) => <span className="font-mono text-[11px] text-muted">{row.phone_masked ?? "—"}</span>,
    },
    {
      key: "note",
      header: "Note",
      ellipsis: true,
      value: (row) => row.note ?? "",
      render: (row) => <span className="text-muted">{row.note ?? "—"}</span>,
      hideBelow: "md",
    },
    {
      key: "when",
      header: "When",
      width: "100px",
      sortable: true,
      value: (row) => row.created_at,
      render: (row) => (
        <span className="text-muted">
          <RelativeTime value={row.created_at} />
        </span>
      ),
    },
  ];

  return (
    <Page>
      <PageHeader
        title="Imports"
        icon={<Icon.Imports size={17} {...ICON} />}
        subtitle="Take a folder of .session and .json pairs into stock. Your files are copied, never moved."
      />

      <PageFill>
        <div className="grid h-full min-h-0 grid-rows-[auto_minmax(0,1fr)] gap-3">
          <Panel
            title="Take delivery"
            icon={<Icon.Imports size={13} {...ICON} />}
            hint="see what a folder holds before you take it"
            rise={1}
            tourId="import-form"
          >
            <div className="flex flex-wrap items-end gap-2.5">
              <div className="min-w-[300px] flex-1">
                <Field label="Folder" hint="e.g. D:\Deliveries\Batch08">
                  <input
                    className={cx(inputClass, "font-mono text-[12px]")}
                    value={path}
                    placeholder="D:\…"
                    onChange={(event) => setPath(event.target.value)}
                    onKeyDown={(event) => event.key === "Enter" && path && !running && !scan.isPending && scan.mutate(path)}
                  />
                </Field>
              </div>
              <div className="w-[200px]">
                <Field label="Note (optional)">
                  <input className={inputClass} value={note} placeholder="delivery 19 Aug" onChange={(event) => setNote(event.target.value)} />
                </Field>
              </div>
              <Button loading={scan.isPending} disabled={!path || running} onClick={() => scan.mutate(path)}>
                <Icon.Scan size={12} {...ICON} />
                Preview
              </Button>
              <Button
                variant="primary"
                loading={start.isPending || running}
                disabled={!path}
                onClick={() => start.mutate()}
                title={preview ? undefined : "You can import without previewing; the same checks run either way."}
              >
                <Icon.Imports size={12} {...ICON} />
                {running ? "Importing" : preview && !pathChanged ? `Import ${preview.new} new` : "Import"}
              </Button>
            </div>

            <p className="mt-2.5 flex items-center gap-1.5 text-[11.5px] text-muted">
              <Icon.Verify size={12} {...ICON} className="shrink-0 text-good" />
              Every account is checked after it arrives: its proxy is dialled, its sign-in is
              tested, and only the ones Telegram still accepts become stock.
            </p>

            {running && (
              <ImportRunning
                progress={task.data?.result?.progress}
                onCancel={() => cancel.mutate()}
                cancelPending={cancel.isPending}
                stalledNoWorker={stalledNoWorker}
              />
            )}

            {problem !== null && (
              <Callout tone="bad" compact className="mt-3">
                {problemDetail(problem)}{" "}
                {problemOf(problem)?.code && (
                  <span className="font-mono text-[11px]">({problemOf(problem)!.code})</span>
                )}
              </Callout>
            )}
            {task.data && ["dead", "failed"].includes(task.data.state) && (
              <Callout tone="bad" compact className="mt-3">
                <div className="flex items-center gap-3">
                  <span className="min-w-0 flex-1">
                    {task.data.state === "dead" && task.data.last_error === "cancelled by operator"
                      ? "Cancelled before the worker started it."
                      : task.data.last_error || "This task failed."}
                  </span>
                  <Button size="sm" variant="ghost" loading={retry.isPending} onClick={() => retry.mutate()}>
                    <Icon.Refresh size={11} {...ICON} />
                    Retry
                  </Button>
                </div>
              </Callout>
            )}

            {preview && !running && <PreviewSummary preview={preview} stale={pathChanged} />}
          </Panel>

          <Panel fill bodyClassName="p-0" rise={2}>
            <Tabs
              value={tab}
              onChange={setTab}
              tabs={[
                { value: "history", label: "History", icon: <Icon.History size={13} {...ICON} />, count: imports.data?.length ?? 0 },
                {
                  value: "quarantine",
                  // "Quarantine" is the word the database uses. What sits here is mostly
                  // accounts Telegram refused — eleven of them on 2026-09-01 — beside a few
                  // broken or half-delivered files, so it is named for the common case.
                  label: "Dead & broken",
                  icon: <Icon.Alert size={13} {...ICON} />,
                  // Numbers, not files. A refused pair puts *two* rows here — the session and
                  // its sidecar — so eleven dead accounts were badged as 22 while the History
                  // column beside it said 11. One of them had to be wrong.
                  count: (() => {
                    const rows = quarantine.data ?? [];
                    // A file with no number of its own — a legacy marker, an unreadable
                    // sidecar — counts as itself; everything else counts once per number.
                    const numbered = new Set(rows.filter((r) => r.phone_masked).map((r) => r.phone_masked));
                    return numbered.size + rows.filter((r) => !r.phone_masked).length;
                  })(),
                },
              ]}
            />

            <div className="min-h-0 flex-1">
              {tab === "history" ? (
                <DataTable
                  id="import-history"
                  rows={imports.data ?? []}
                  columns={historyColumns}
                  getKey={(row) => row.id}
                  loading={imports.isLoading}
                  error={imports.error}
                  onRetry={() => imports.refetch()}
                  onRowClick={(row) => openReport(row.id)}
                  rowTone={(row) => (row.status === "failed" ? "bad" : row.refused ? "warn" : undefined)}
                  dense
                  searchPlaceholder="Folder or note"
                  actions={(row) => (
                    <Button size="sm" variant="ghost" onClick={() => openReport(row.id)}>
                      Report
                      <Icon.ChevronRight size={12} {...ICON} />
                    </Button>
                  )}
                  actionsWidth="96px"
                  empty={
                    <EmptyState
                      title="Nothing imported yet"
                      hint="Point the box above at a folder of .session and .json pairs."
                      icon={<Icon.Imports size={16} {...ICON} />}
                    />
                  }
                />
              ) : (
                <DataTable
                  id="quarantine"
                  rows={quarantine.data ?? []}
                  columns={quarantineColumns}
                  getKey={(row) => row.id}
                  loading={quarantine.isLoading}
                  error={quarantine.error}
                  onRetry={() => quarantine.refetch()}
                  dense
                  searchPlaceholder="File or number"
                  empty={
                    <EmptyState
                      title="Nothing set aside"
                      hint="Accounts Telegram refused, and files that arrived broken or half a pair, wait here. A session with no .json is often what a finished sale leaves behind, not a fault."
                      icon={<Icon.Ok size={16} {...ICON} />}
                    />
                  }
                />
              )}
            </div>
          </Panel>
        </div>
      </PageFill>

      {report && (
        <ImportReportModal
          report={report}
          onClose={() => setReport(null)}
          onViewQuarantine={() => setTab("quarantine")}
        />
      )}
    </Page>
  );
}

/** One pair's exit: `host:port` and what it answered when we dialled Telegram through it.

   A bare TCP connect to the exit proves almost nothing — a dead exit still accepts TCP and
   so does a wrong password — so the preview runs a real SOCKS5 handshake. The distinction
   between "gone" and "rejected our credentials" is the whole point: they need different
   fixes, and the second is invisible to every check that came before. */
function ExitCell({ item }: { item: ImportPreviewItem }) {
  if (!item.proxy_code) return <span className="text-[11px] text-faint">—</span>;

  const LABELS: Record<string, string> = {
    reachable: "reachable",
    auth_failed: "credentials rejected",
    refused: "refused",
    unreachable: "not answering",
    dns_failed: "will not resolve",
    no_proxy: "no proxy — your own IP",
    unsupported: "unsupported type",
  };
  const ok = item.proxy_code === "reachable";
  return (
    <span className="flex flex-col gap-0.5" title={item.proxy_detail ?? undefined}>
      <Pill size="sm" kind="plain" tone={ok ? "good" : "bad"} value={LABELS[item.proxy_code] ?? item.proxy_code} />
      {item.proxy_label && <span className="font-mono text-[10.5px] text-faint">{item.proxy_label}</span>}
    </span>
  );
}

/** What the import actually produced — the answer to "so can I sell any of these?".
 *
 *  "31 imported ✅" is not that answer. Six things have to be true at once before an account
 *  can be sold, and each is recorded somewhere different; this counts every account against
 *  the *first* one it fails, because counting them all would report the same 31 accounts
 *  under four headings and hide that one fix clears them. */
function AdmissionVerdict({ scan }: { scan: ImportScan }) {
  const r = scan.readiness;
  if (!r) return null;

  const BLOCKER_LABEL: Record<string, string> = {
    credentials: "no API credentials",
    exit: "exit not working",
    alive: "not verified yet",
    twofa: "cloud password we do not hold",
    country: "country unresolved",
    buyer: "no buyer wants it",
  };
  const blockers = Object.entries(r.blockers).sort((a, b) => b[1] - a[1]);

  return (
    <div className="mt-3 rounded-[7px] border border-line bg-sunken px-3 py-2.5">
      <div className="flex flex-wrap items-baseline gap-x-2 text-[12.5px]">
        <span className="font-semibold text-ink">
          {r.ready > 0 ? (
            <>
              <span className="text-good font-mono tabular-nums">{r.ready}</span> of {r.total} can be sold now
            </>
          ) : (
            <>None of the {r.total} can be sold yet</>
          )}
        </span>
        {r.ready > 0 && r.revenue_cents > 0 && (
          <span className="text-muted">
            worth {money(r.revenue_cents)} at today&rsquo;s best prices
          </span>
        )}
        {r.in_flight > 0 && <span className="text-faint">· {r.in_flight} already offered or sold</span>}
      </div>

      {blockers.length > 0 && (
        <div className="mt-2 flex flex-col gap-1">
          {blockers.map(([key, count]) => (
            <div key={key} className="flex items-baseline gap-2 text-[11.5px]">
              <span className="w-[34px] shrink-0 text-right font-semibold font-mono tabular-nums text-warn">{count}</span>
              <span className="text-muted">{BLOCKER_LABEL[key] ?? key}</span>
              {/* Each account is counted once, against the first thing standing in its way —
                  so the top row is the single fix that unblocks the most stock. */}
              {key === blockers[0][0] && blockers.length > 1 && (
                <span className="text-faint">— fix this first</span>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/** The database's word for an outcome, and the operator's. */
const OUTCOME_WORD: Record<string, string> = {
  imported: "taken in",
  duplicate: "already held",
  quarantined: "broken",
  resolved: "completed a pair",
};

/** What a running import has done so far, from `Task.result.progress`.

 *  Before the worker's first progress write lands, or while an older task runs, there is
 *  no contract to render — so this falls back to the plain "one pair at a time" callout
 *  instead of showing zeros the operator would read as a stuck import. */
function ImportRunning({
  progress,
  onCancel,
  cancelPending,
  stalledNoWorker,
}: {
  progress?: ImportProgress;
  onCancel: () => void;
  cancelPending: boolean;
  stalledNoWorker?: boolean;
}) {
  const cancelButton = (
    <Button size="sm" variant="ghost" loading={cancelPending} onClick={onCancel}>
      <Icon.Fail size={11} {...ICON} />
      Cancel
    </Button>
  );

  if (stalledNoWorker) {
    return (
      <Callout tone="warn" compact className="mt-3" icon={<Icon.Alert size={13} {...ICON} />}>
        <span className="flex flex-1 items-center gap-3">
          <span>
            This import is queued, but the background worker is not running, so it cannot start.
            Restart the app, then it will begin on its own — or cancel it.
          </span>
          {cancelButton}
        </span>
      </Callout>
    );
  }

  if (!progress) {
    return (
      <Callout tone="info" compact className="mt-3" icon={<Icon.Spinner size={13} {...ICON} className="animate-spin" />}>
        <span className="flex flex-1 items-center gap-3">
          <span>Reading one pair at a time — duplicates skipped, broken artefacts quarantined, and nothing in the source folder modified.</span>
          {cancelButton}
        </span>
      </Callout>
    );
  }

  return (
    <div className="mt-3 rounded-[8px] border border-line bg-sunken px-3 py-2.5">
      <div className="flex items-center gap-2 text-[12px] font-semibold text-ink">
        <Icon.Spinner size={13} {...ICON} className="animate-spin self-center text-accent" />
        <span className="flex items-baseline gap-2">
          Importing {progress.processed} of {progress.total}
          <span className="font-normal font-mono tabular-nums text-muted">{progress.percentage}%</span>
        </span>
        <span className="ml-auto">{cancelButton}</span>
      </div>
      <Progress className="mt-2" value={progress.processed} max={progress.total} />
      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11.5px]">
        {/* Plain words. "duplicate" and "quarantined" are what the database calls these; the
            operator calls them "already held" and "set aside", and the rest of this page
            already does too. */}
        <Outcome label="taken in" value={progress.imported} tone="text-good" />
        <Outcome label="already held" value={progress.duplicate} tone="text-muted" />
        {/* "broken", not "dead": while the folder is being read, Telegram has not been asked
            about anything yet. A pair set aside here is unreadable, half-delivered, or a
            legacy marker. Accounts *Telegram* refuses are found by the health scan afterwards,
            and those are what the Dead column and the Dead & broken tab fill up with. */}
        <Outcome label="broken" value={progress.quarantined} tone="text-warn" />
        <Outcome label="failed" value={progress.failed} tone="text-bad" />
      </div>
      {/* Which number it has just done. A bar that only moves says a folder is being read; a
          number says which one, which is what is wanted when a big delivery slows down. */}
      {progress.current && (
        <div className="mt-2 flex items-baseline gap-2 border-t border-line pt-2 text-[11.5px]">
          <span className="text-faint">Just done</span>
          <span className="font-mono tabular-nums text-ink">{progress.current}</span>
          {progress.current_outcome && (
            <span className="text-muted">{OUTCOME_WORD[progress.current_outcome] ?? progress.current_outcome}</span>
          )}
        </div>
      )}
    </div>
  );
}

/* ============================================================ preview summary */

function PreviewSummary({ preview, stale }: { preview: ImportPreview; stale: boolean }) {
  const [filter, setFilter] = useState<string>("all");
  const shown = preview.items.filter(
    (item) => filter === "all" || item.status === filter || (filter === "new" && item.status === "resolves_orphan"),
  );
  const tiles = [
    { key: "new", label: "New", value: preview.new, tone: "text-good" },
    { key: "duplicate", label: "Already held", value: preview.duplicates, tone: preview.duplicates ? "text-muted" : "text-faint" },
    { key: "orphan", label: "Half a pair", value: preview.orphans, tone: preview.orphans ? "text-warn" : "text-faint" },
    { key: "incomplete", label: "Cannot dial", value: preview.incomplete, tone: preview.incomplete ? "text-bad" : "text-faint" },
    { key: "unreadable", label: "Unreadable", value: preview.unreadable, tone: preview.unreadable ? "text-bad" : "text-faint" },
  ];
  return (
    <div className={cx("mt-3 rounded-[8px] border border-line bg-sunken", stale && "opacity-60")}>
      <div className="flex flex-wrap items-center gap-x-5 gap-y-1 border-b border-line px-3 py-2">
        <span className="flex items-center gap-1.5 text-[12px] font-semibold text-ink">
          <Icon.Scan size={13} {...ICON} className="text-accent" />
          Scanned {preview.found} item{preview.found === 1 ? "" : "s"}
          {stale && <span className="font-normal text-faint">— for a different path; preview again</span>}
        </span>
        {tiles.map((tile) => (
          <button
            key={tile.key}
            type="button"
            onClick={() => setFilter(filter === tile.key ? "all" : tile.key)}
            className={cx(
              "press rounded-[6px] px-1.5 py-0.5 text-[12px]",
              filter === tile.key ? "bg-accent-soft text-accent" : "hover:bg-surface",
            )}
          >
            <span className={cx("font-semibold font-mono tabular-nums", tile.tone)}>{tile.value}</span>{" "}
            <span className="text-muted">{tile.label}</span>
          </button>
        ))}
        {preview.resolves_orphans > 0 && (
          <span className="text-[11.5px] text-good">{preview.resolves_orphans} complete an orphan already waiting</span>
        )}
        {Object.keys(preview.by_country).length > 0 && (
          <span className="ml-auto flex flex-wrap items-center gap-1.5 text-[11px] text-muted">
            {Object.entries(preview.by_country).slice(0, 8).map(([iso, count]) => (
              <span key={iso} className="inline-flex items-center gap-1 rounded bg-surface px-1.5 py-0.5 ring-1 ring-line">
                <Flag iso={iso} size={14} />
                {iso.toUpperCase()} {count}
              </span>
            ))}
          </span>
        )}
      </div>
      {preview.new === 0 && preview.found > 0 && (
        <p className="border-b border-line px-3 py-2 text-[12px] text-muted">
          Nothing new here — every number is already held or cannot be paired. Importing is harmless and changes nothing.
        </p>
      )}
      {preview.proxy_failing > 0 && (
        <p className="border-b border-line px-3 py-2 text-[12px] text-bad">
          <strong>{preview.proxy_failing}</strong> of {preview.found} would dial through an exit that is
          not answering. Importing still works — the files are taken into the vault either way — but
          nothing can be verified or sold until the exit does, and a dead exit spends accounts silently.
        </p>
      )}
      {preview.incomplete > 0 && (
        <p className="border-b border-line px-3 py-2 text-[12px] text-bad">
          <strong>{preview.incomplete}</strong> sidecar{preview.incomplete === 1 ? " is" : "s are"} missing the
          API credentials, so no Telegram client could ever be built for {preview.incomplete === 1 ? "it" : "them"}.
          {preview.incomplete === 1 ? " It goes" : " They go"} to quarantine rather than into inventory, and can be
          resolved later if a complete sidecar arrives.
        </p>
      )}
      {preview.warnings.map((warning) => (
        <p key={warning} className="border-b border-line px-3 py-1.5 text-[11.5px] text-warn">
          {warning}
        </p>
      ))}
      <div className="scroll-area max-h-56">
        <table className="w-full border-collapse">
          <thead className="thead sticky top-0">
            <tr>
              <th className="border-b border-line px-3 py-1.5 text-left">File</th>
              <th className="w-[120px] border-b border-line px-3 py-1.5 text-left">Number</th>
              <th className="w-[130px] border-b border-line px-3 py-1.5 text-left">Result</th>
              <th className="border-b border-line px-3 py-1.5 text-left">Detail</th>
              <th className="w-[170px] border-b border-line px-3 py-1.5 text-left">Exit</th>
              <th className="w-[150px] border-b border-line px-3 py-1.5 text-left">Country</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((item, index) => (
              <tr key={`${item.stem}-${index}`} className="row-hover border-b border-line bg-surface last:border-0">
                <td className="px-3 py-1 font-mono text-[11px] text-ink">{item.stem}</td>
                <td className="px-3 py-1 font-mono text-[11px] text-muted">{item.phone_masked}</td>
                <td className="px-3 py-1">
                  <Pill
                    size="sm"
                    kind="plain"
                    value={item.status === "resolves_orphan" ? "completes orphan" : item.status}
                    tone={
                      item.status === "new" || item.status === "resolves_orphan"
                        ? "good"
                        : item.status === "duplicate"
                          ? "neutral"
                          : item.status === "orphan"
                            ? "warn"
                            : "bad"
                    }
                  />
                </td>
                <td className="px-3 py-1 text-[11.5px] text-muted">
                  {item.detail}
                  {item.missing_recommended.length > 0 && (
                    <span className="ml-1.5 text-[11px] text-warn">no {item.missing_recommended.join(", no ")}</span>
                  )}
                </td>
                <td className="px-3 py-1">
                  <ExitCell item={item} />
                </td>
                <td className="px-3 py-1 text-[11.5px] text-muted">
                  {item.country_iso ? (
                    <span className="inline-flex items-center gap-1.5">
                      <Flag iso={item.country_iso} size={14} />
                      {item.country_name ?? countryName(item.country_iso)}
                    </span>
                  ) : (
                    "—"
                  )}
                </td>
              </tr>
            ))}
            {shown.length === 0 && (
              <tr>
                <td colSpan={6} className="px-3 py-4 text-center text-[11.5px] text-faint">
                  Nothing in this group.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/* ================================================================ report modal */

function ImportReportModal({
  report,
  onClose,
  onViewQuarantine,
}: {
  report: ImportReport;
  onClose: () => void;
  /** Actually go to the quarantine list. The button used to only close the modal. */
  onViewQuarantine: () => void;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [view, setView] = useState<"all" | "imported" | "duplicate" | "quarantined">("all");
  const nothingNew = report.imported === 0 && report.found > 0;

  const scan = useQuery({
    queryKey: ["import-scan", report.import_id],
    queryFn: () => api.importScan(report.import_id),
    refetchInterval: (query) => (query.state.data?.done ? false : 1500),
  });

  const rescan = useMutation({
    mutationFn: () => api.importRescan(report.import_id),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: ["import-scan", report.import_id] });
      toast.success("Scan queued", `${result.verify_queued} account(s) will be dialled again.`);
    },
    onError: (error) => toast.error("Could not queue that scan", problemDetail(error)),
  });

  const items = useMemo(
    () =>
      report.items.filter((item) =>
        view === "all"
          ? true
          : view === "imported"
            ? item.outcome === "imported" || item.outcome === "resolved"
            : item.outcome === view,
      ),
    [report.items, view],
  );

  const scanData = scan.data;
  const outcomes = scanData?.outcomes ?? {};

  return (
    <Modal
      width="xl"
      title={report.status === "failed" ? "Import failed" : nothingNew ? "Nothing new arrived" : "Import complete"}
      subtitle={
        <span className="font-mono text-[11px]">
          {report.source_path} · {(report.duration_ms / 1000).toFixed(1)} s
        </span>
      }
      icon={<Icon.Check size={16} {...ICON} />}
      onClose={onClose}
      footer={
        <>
          {report.quarantined > 0 && (
            <Button
              variant="ghost"
              onClick={() => {
                onClose();
                onViewQuarantine();
              }}
            >
              View quarantine
            </Button>
          )}
          <Button
            variant="ghost"
            onClick={() =>
              /* An anchor, not a new tab: the report is a download, and `window.open` left
                 a blank window behind every time. `downloadFile` is what the rest of the
                 app uses since the conversation exports landed. */
              downloadFile(api.importReportCsvUrl(report.import_id, report.quarantined > 0))
            }
          >
            <Icon.Export size={12} {...ICON} />
            {report.quarantined > 0 ? "Download errors (.csv)" : "Download report (.csv)"}
          </Button>
          <Button
            onClick={() => {
              onClose();
              navigate(`/inventory?import=${report.import_id}`);
            }}
          >
            <Icon.Inventory size={12} {...ICON} />
            Open these accounts
          </Button>
          <Button variant="primary" onClick={onClose}>
            Done
          </Button>
        </>
      }
    >
      {/* ------------------------------------------------------- the counts
          Custody on the left, admission on the right (D41). "Imported 7" was the wrong
          headline: it counted files copied, while three of the seven were already sold and
          four could not be dialled at all. What an operator came to find out is how many
          of these they can sell, so the scan's own numbers stand beside the copy's. */}
      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
        <Tile label="Taken in" value={report.found} />
        <Tile label="Admitted" value={scanData ? scanData.admitted : report.imported} tone="good" />
        <Tile
          label="Refused by Telegram"
          value={scanData?.rejected ?? 0}
          tone={scanData?.rejected ? "warn" : "faint"}
        />
        <Tile
          label={scanData && scanData.pending > 0 ? "Awaiting proof" : "Already held"}
          value={scanData && scanData.pending > 0 ? scanData.pending : report.duplicates_skipped}
          tone={scanData && scanData.pending > 0 ? "neutral" : report.duplicates_skipped ? "neutral" : "faint"}
        />
      </div>
      {report.quarantined > 0 && (
        <p className="mt-2 text-[11.5px] text-muted">
          {report.quarantined} file{report.quarantined === 1 ? "" : "s"} could not be paired or read
          and {report.quarantined === 1 ? "is" : "are"} held in quarantine.
        </p>
      )}

      <div className="mt-3 space-y-2">
        {report.orphans_resolved > 0 && (
          <Callout tone="good" compact>
            {report.orphans_resolved} orphan{report.orphans_resolved === 1 ? "" : "s"} completed by this import.
          </Callout>
        )}
        {nothingNew && (
          <Callout tone="neutral" compact>
            Every item was already held or could not be paired. That is a normal result for a folder you have imported before.
          </Callout>
        )}
        {report.status === "failed" && report.error && (
          <Callout tone="bad" compact>
            {report.error}
          </Callout>
        )}
        {report.warnings.map((warning) => (
          <Callout key={warning} tone="warn" compact>
            {warning}
          </Callout>
        ))}
        {!report.reconciles && (
          <Callout tone="bad" compact>
            Counts do not reconcile. This is a bug — please report it.
          </Callout>
        )}
      </div>

      {/* ----------------------------------------------------- the scan
          Driven by what the scan actually has to say, not by the copy count: an import
          whose accounts were all refused still has a scan worth reading, and after D41 the
          rows it created may no longer exist to be counted. */}
      {(report.imported > 0 || (scanData?.total ?? 0) > 0) && (
        <section className="mt-4 rounded-[8px] border border-line">
          <div className="flex items-center justify-between gap-3 border-b border-line px-3 py-2">
            <span className="flex items-center gap-2 text-[12.5px] font-semibold text-ink">
              {scanData?.verification_skipped ? (
                <Icon.Verify size={13} {...ICON} className="text-muted" />
              ) : scanData && !scanData.done ? (
                <Icon.Spinner size={13} {...ICON} className="animate-spin text-accent" />
              ) : (
                <Icon.Verify size={13} {...ICON} className="text-good" />
              )}
              Health scan
              <span className="font-normal text-muted">
                {scanData?.verification_skipped
                  ? "Verification skipped"
                  : scanData
                    ? scanData.done
                      ? `${scanData.checked} of ${scanData.total} checked`
                      : scanData.retrying > 0
                        ? `${scanData.checked} of ${scanData.total} checked · ${scanData.retrying} getting a fresh exit`
                        : `${scanData.checked} of ${scanData.total} checked · ${scanData.pending} waiting`
                    : "starting"}
              </span>
            </span>
            <Button size="sm" variant="ghost" loading={rescan.isPending} onClick={() => rescan.mutate()}>
              <Icon.Refresh size={11} {...ICON} />
              Scan again
            </Button>
          </div>
          <div className="px-3 py-2.5">
            {scanData?.verification_skipped ? (
              <Callout tone="neutral" compact>
                Verification was not requested for this import — nothing was queued, and no account has been
                proved to sign in. Use “Scan again” to run the proof now.
              </Callout>
            ) : (
              <>
                <Progress value={scanData?.checked ?? 0} max={scanData?.total ?? report.imported} tone={scanData?.done ? "good" : "accent"} />
                <div className="mt-2.5 flex flex-wrap gap-x-4 gap-y-1 text-[12px]">
                  <Outcome label="alive · sellable" value={outcomes.alive ?? 0} tone="text-good" />
                  <Outcome label="dead" value={outcomes.dead ?? 0} tone="text-bad" />
                  <Outcome label="banned" value={outcomes.banned ?? 0} tone="text-bad" />
                  <Outcome label="cloud password" value={outcomes.needs_2fa ?? 0} tone="text-warn" />
                  <Outcome label="unreachable" value={outcomes.unreachable ?? 0} tone="text-warn" />
                  <Outcome label="getting a fresh exit" value={outcomes.retrying ?? 0} tone="text-accent" />
                  <Outcome label="waiting" value={outcomes.pending ?? 0} tone="text-faint" />
                </div>
              </>
            )}
            {scanData && scanData.proxies.length > 0 && <Exits rows={scanData.proxies} />}
            {/* An unreachable account is not a verdict and is not left to rot: the import gives
                it a fresh exit and asks again (D43). While that is happening the count sits under
                "getting a fresh exit"; what is left afterwards is a genuinely unresolved network
                case, still retryable, and still not a dead account. */}
            {(scanData?.retrying ?? 0) > 0 && (
              <Callout tone="info" compact className="mt-2.5">
                Reprocessing {scanData?.retrying} unreachable account
                {(scanData?.retrying ?? 0) === 1 ? "" : "s"} — each is given a new exit IP in its own
                country and dialled again. Whatever it answers this time becomes its status.
              </Callout>
            )}
            {(outcomes.unreachable ?? 0) > 0 && (scanData?.retrying ?? 0) === 0 && (
              <Callout tone="warn" compact className="mt-2.5">
                Still unreachable after a fresh exit — a network case, not a verdict. These accounts
                were left exactly as they were and can be retried again (<em>Fresh exit</em> on
                Inventory); they are <strong>not</strong> dead.
              </Callout>
            )}
            {scanData?.readiness && <AdmissionVerdict scan={scanData} />}
          </div>
        </section>
      )}

      {/* ------------------------------------------------------ per file */}
      <div className="mt-4 flex items-center justify-between gap-3">
        <p className="text-[11.5px] font-semibold uppercase tracking-[0.05em] text-faint">Every file</p>
        <Segmented
          size="sm"
          value={view}
          onChange={setView}
          options={[
            { value: "all", label: "All", count: report.items.length },
            { value: "imported", label: "Imported", count: report.imported },
            { value: "duplicate", label: "Duplicates", count: report.duplicates_skipped },
            { value: "quarantined", label: "Quarantined", count: report.quarantined },
          ]}
        />
      </div>
      {report.items.length === 0 ? (
        <p className="mt-2 rounded-[6px] border border-line bg-sunken px-2.5 py-2 text-[11.5px] text-muted">
          No per-file detail was recorded for this import.
        </p>
      ) : (
        <div className="scroll-area mt-2 max-h-60 rounded-[6px] border border-line">
          <table className="w-full border-collapse">
            <thead className="thead sticky top-0">
              <tr>
                <th className="border-b border-line px-3 py-1.5 text-left">Number</th>
                <th className="w-[112px] border-b border-line px-3 py-1.5 text-left">Outcome</th>
                <th className="border-b border-line px-3 py-1.5 text-left">Detail</th>
                <th className="w-[150px] border-b border-line px-3 py-1.5 text-left">Country</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item, index) => (
                <tr key={index} className="row-hover border-b border-line last:border-0">
                  <td className="px-3 py-1 font-mono text-[11px]">{item.phone_masked}</td>
                  <td className="px-3 py-1">
                    <Pill
                      size="sm"
                      kind="plain"
                      value={item.outcome}
                      tone={
                        item.outcome === "imported" || item.outcome === "resolved"
                          ? "good"
                          : item.outcome === "duplicate"
                            ? "neutral"
                            : "warn"
                      }
                    />
                  </td>
                  <td className="px-3 py-1 text-[11px] text-muted">{item.detail}</td>
                  <td className="px-3 py-1 text-[11px] text-muted">
                    {item.country_iso ? (
                      <span className="inline-flex items-center gap-1.5">
                        <Flag iso={item.country_iso} size={14} />
                        {countryName(item.country_iso)}
                      </span>
                    ) : (
                      ""
                    )}
                  </td>
                </tr>
              ))}
              {items.length === 0 && (
                <tr>
                  <td colSpan={4} className="px-3 py-4 text-center text-[11.5px] text-faint">
                    Nothing in this group.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </Modal>
  );
}

/** The import's exits, one line per endpoint rather than one chip per credential.
 *
 *  A provider that varies only the password — kookeey puts the country there — produces a
 *  row per account with an identical `host:port` and an identical username. The report used
 *  to render each as its own chip: seven copies of "gate.kookeey.info:1000 · dead · 1
 *  account", which tells an operator nothing and hides that it is one outage, not seven.
 *  Grouped by endpoint, with the countries the credentials dial for and one shared reason. */
function Exits({ rows }: { rows: ImportExit[] }) {
  const groups = useMemo(() => {
    const byEndpoint = new Map<string, { label: string; rows: ImportExit[] }>();
    for (const row of rows) {
      const label = `${row.host}:${row.port}`;
      const group = byEndpoint.get(label) ?? { label, rows: [] };
      group.rows.push(row);
      byEndpoint.set(label, group);
    }
    return [...byEndpoint.values()].map((group) => {
      const accounts = group.rows.reduce((sum, row) => sum + row.accounts, 0);
      const countries = [...new Set(group.rows.flatMap((row) => row.countries))].sort();
      const healths = [...new Set(group.rows.map((row) => row.health))];
      // The worst health wins the dot: one dead exit in a group is an outage to look at.
      const health = healths.includes("dead")
        ? "dead"
        : healths.includes("degraded")
          ? "degraded"
          : healths.includes("unknown")
            ? "unknown"
            : "ok";
      // "Not checked yet" is not "rejected". A proxy row is created by the import and
      // starts `unknown` until `check_proxies` dials it — and that task queues *behind*
      // every verification, so for the whole of a 40-account scan the exits are simply
      // unexamined. Reading `health !== "ok"` as failure made the report announce "all
      // rejected" about exits the preview had just proved reachable (2026-08-31).
      const failing = group.rows.filter(
        (row) => row.health === "dead" || row.health === "degraded",
      );
      const unchecked = group.rows.filter((row) => row.health === "unknown");
      const reasons = [...new Set(failing.map((row) => row.detail).filter(Boolean))];
      return {
        ...group,
        accounts,
        countries,
        health,
        credentials: group.rows.length,
        failingCount: failing.length,
        uncheckedCount: unchecked.length,
        reason: reasons.length === 1 ? reasons[0] : "",
        authFailed: failing.some((row) => row.code === "auth_failed"),
      };
    });
  }, [rows]);

  return (
    <div className="mt-2.5 flex flex-col gap-1.5">
      {groups.map((group) => (
        <div key={group.label} className="rounded-[6px] border border-line bg-sunken px-2.5 py-1.5">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11.5px]">
            <span
              className={cx(
                "h-[6px] w-[6px] shrink-0 rounded-full",
                group.health === "ok" ? "bg-good" : group.health === "dead" ? "bg-bad" : group.health === "degraded" ? "bg-warn" : "bg-line-strong",
              )}
            />
            <span className="font-mono text-muted">{group.label}</span>
            <span className="text-faint">
              {group.accounts} account{group.accounts === 1 ? "" : "s"}
              {group.credentials > 1 && ` · ${group.credentials} credentials`}
            </span>
            {group.countries.length > 0 && (
              <span className="flex flex-wrap items-center gap-1">
                {group.countries.map((iso) => (
                  <Flag key={iso} iso={iso} size={12} />
                ))}
              </span>
            )}
            <span
              className={cx(
                "ml-auto",
                group.failingCount > 0
                  ? "text-bad"
                  : group.uncheckedCount > 0
                    ? "text-faint"
                    : "text-good",
              )}
            >
              {group.failingCount === 0 && group.uncheckedCount === 0
                ? "reachable"
                : group.failingCount === 0
                  ? "not dialled yet"
                  : group.failingCount === group.credentials
                    ? "all rejected"
                    : `${group.failingCount} of ${group.credentials} failing`}
            </span>
          </div>
          {group.reason && <p className="mt-1 text-[11px] text-muted">{group.reason}</p>}
          {group.authFailed && (
            /* One cause, and it has now produced two total outages: the provider's
               account-wide security identity changed and .env still holds the old one.
               Saying so here saves the hour it took to find the first time. */
            <p className="mt-1 text-[11px] text-warn">
              Rejected credentials are an identity change, not a broken exit — update the security
              name and pass in <span className="font-mono">.env</span>, then re-associate the
              accounts. See <span className="font-mono">docs/kookeey/SECURITY.md</span>.
            </p>
          )}
        </div>
      ))}
    </div>
  );
}

function Tile({ label, value, tone = "ink" }: { label: string; value: number; tone?: "ink" | "good" | "warn" | "neutral" | "faint" }) {
  const color = { ink: "text-ink", good: "text-good", warn: "text-warn", neutral: "text-muted", faint: "text-faint" }[tone];
  return (
    <div className="rounded-[7px] border border-line bg-sunken px-3 py-2">
      <p className="text-[11px] font-medium text-muted">{label}</p>
      <p className={cx("mt-0.5 font-mono text-[22px] font-medium leading-none tabular-nums", color)}>{value}</p>
    </div>
  );
}

function Outcome({ label, value, tone }: { label: string; value: number; tone: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className={cx("font-semibold font-mono tabular-nums", value ? tone : "text-faint")}>{value}</span>
      <span className="text-muted">{label}</span>
    </span>
  );
}
