/**
 * Imports — take delivery, and know exactly what arrived.
 *
 * The completion report is a modal because the operator asked for one, and because it is
 * the one moment that must be read rather than noticed. Counts always reconcile, and a
 * duplicate is a normal outcome, never an error (B1).
 */

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError, type ImportReport } from "../../api/client";
import {
  Button,
  EmptyState,
  ErrorState,
  Field,
  Modal,
  RelativeTime,
  Skeleton,
  cx,
  inputClass,
} from "../../components/ui";

export function ImportsPage() {
  const queryClient = useQueryClient();
  const [path, setPath] = useState("");
  const [note, setNote] = useState("");
  const [taskId, setTaskId] = useState<number | null>(null);
  const [report, setReport] = useState<ImportReport | null>(null);
  const [problem, setProblem] = useState<ApiError | null>(null);

  const imports = useQuery({ queryKey: ["imports"], queryFn: api.imports });
  const quarantine = useQuery({ queryKey: ["quarantine"], queryFn: () => api.quarantine(false) });

  const start = useMutation({
    mutationFn: () => api.startImport(path, note || undefined),
    onSuccess: (task) => {
      setProblem(null);
      setTaskId(task.id);
    },
    onError: (error) => setProblem(error as ApiError),
  });

  // The import runs as a task; poll it until the report exists.
  const task = useQuery({
    queryKey: ["task", taskId],
    queryFn: () => api.task(taskId as number),
    enabled: taskId !== null,
    refetchInterval: (query) =>
      query.state.data && ["done", "failed", "dead"].includes(query.state.data.state) ? false : 700,
  });

  useEffect(() => {
    const finished = task.data;
    if (!finished || finished.state !== "done" || !finished.result?.import_id) return;
    api.importReport(Number(finished.result.import_id)).then((loaded) => {
      setReport(loaded);
      setTaskId(null);
      queryClient.invalidateQueries({ queryKey: ["imports"] });
      queryClient.invalidateQueries({ queryKey: ["quarantine"] });
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      queryClient.invalidateQueries({ queryKey: ["account-stats"] });
    });
  }, [task.data, queryClient]);

  const running = taskId !== null && task.data?.state !== "done";

  return (
    <div className="flex h-full flex-col">
      <header className="border-b border-slate-200 px-5 py-4 dark:border-slate-800">
        <h1 className="text-lg font-semibold text-slate-900 dark:text-slate-100">Imports</h1>
        <p className="mt-1 text-sm text-slate-500">
          Point at any local folder of <code className="font-mono text-xs">.session</code> +{" "}
          <code className="font-mono text-xs">.json</code> pairs. Files are copied, never moved, and
          re-running over the same folder is safe.
        </p>
      </header>

      <div className="min-h-0 flex-1 overflow-auto p-5">
        <section className="max-w-3xl rounded border border-slate-200 p-4 dark:border-slate-800">
          <div className="grid gap-3 sm:grid-cols-[1fr_240px]">
            <Field label="Folder" hint="e.g. D:\SB Pro\TG AC - Session & Json">
              <input
                className={inputClass}
                value={path}
                placeholder="D:\…"
                onChange={(event) => setPath(event.target.value)}
                onKeyDown={(event) => event.key === "Enter" && path && start.mutate()}
              />
            </Field>
            <Field label="Note (optional)">
              <input
                className={inputClass}
                value={note}
                placeholder="delivery 19 Aug"
                onChange={(event) => setNote(event.target.value)}
              />
            </Field>
          </div>
          <div className="mt-3 flex items-center gap-3">
            <Button variant="primary" disabled={!path || start.isPending || running} onClick={() => start.mutate()}>
              {running ? "Importing…" : "Import"}
            </Button>
            {running && (
              <span className="text-sm text-slate-500">
                Reading one pair at a time — duplicates are skipped, broken artefacts are quarantined.
              </span>
            )}
          </div>
          {problem && (
            <p className="mt-3 text-sm text-rose-700 dark:text-rose-300">
              {problem.problem.detail} <span className="font-mono text-xs">({problem.code})</span>
            </p>
          )}
          {task.data?.state === "dead" && (
            <p className="mt-3 text-sm text-rose-700 dark:text-rose-300">{task.data.last_error}</p>
          )}
        </section>

        <section className="mt-8">
          <h2 className="mb-2 text-sm font-semibold text-slate-700 dark:text-slate-200">History</h2>
          {imports.isLoading && <Skeleton rows={3} />}
          {imports.isError && <ErrorState error={imports.error} onRetry={() => imports.refetch()} />}
          {imports.data?.length === 0 && <EmptyState title="Nothing imported yet" />}
          {!!imports.data?.length && (
            <table className="w-full text-sm">
              <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
                <tr className="border-b border-slate-200 dark:border-slate-800">
                  <th className="py-2 font-medium">When</th>
                  <th className="py-2 font-medium">Source</th>
                  <th className="py-2 font-medium text-right">Found</th>
                  <th className="py-2 font-medium text-right">Imported</th>
                  <th className="py-2 font-medium text-right">Duplicates</th>
                  <th className="py-2 font-medium text-right">Quarantined</th>
                  <th className="py-2 font-medium text-right">Resolved</th>
                  <th className="py-2" />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {imports.data.map((row) => (
                  <tr key={row.id} className="h-9">
                    <td className="text-slate-500"><RelativeTime value={row.started_at} /></td>
                    <td className="max-w-md truncate font-mono text-xs text-slate-600 dark:text-slate-300" title={row.source_path}>
                      {row.source_path}
                      {row.operator_note && <span className="ml-2 text-slate-400">— {row.operator_note}</span>}
                    </td>
                    <td className="text-right tabular-nums">{row.found_pairs}</td>
                    <td className="text-right tabular-nums text-emerald-700 dark:text-emerald-400">{row.imported}</td>
                    <td className="text-right tabular-nums text-slate-500">{row.duplicates_skipped}</td>
                    <td className={cx("text-right tabular-nums", row.quarantined ? "text-amber-700 dark:text-amber-400" : "text-slate-400")}>
                      {row.quarantined}
                    </td>
                    <td className="text-right tabular-nums text-slate-500">{row.orphans_resolved || "—"}</td>
                    <td className="text-right">
                      <Button variant="ghost" onClick={() => api.importReport(row.id).then(setReport)}>
                        Report
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>

        <section className="mt-8">
          <h2 className="mb-2 text-sm font-semibold text-slate-700 dark:text-slate-200">
            Quarantine{" "}
            <span className="font-normal text-slate-500">— artefacts that could not become accounts</span>
          </h2>
          {quarantine.data?.length === 0 && (
            <EmptyState title="Nothing in quarantine" hint="Orphans and unreadable files would appear here." />
          )}
          {!!quarantine.data?.length && (
            <table className="w-full text-sm">
              <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
                <tr className="border-b border-slate-200 dark:border-slate-800">
                  <th className="py-2 font-medium">Reason</th>
                  <th className="py-2 font-medium">File</th>
                  <th className="py-2 font-medium">Number</th>
                  <th className="py-2 font-medium">Note</th>
                  <th className="py-2 font-medium">When</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {quarantine.data.map((row) => (
                  <tr key={row.id} className="h-9">
                    <td>
                      <span className="rounded bg-amber-500/10 px-1.5 py-0.5 text-[11px] font-medium text-amber-700 ring-1 ring-inset ring-amber-500/25 dark:text-amber-300">
                        {row.reason.replace(/_/g, " ")}
                      </span>
                    </td>
                    <td className="font-mono text-xs text-slate-600 dark:text-slate-300">{row.filename}</td>
                    <td className="font-mono text-xs text-slate-500">{row.phone_masked ?? "—"}</td>
                    <td className="text-slate-500">{row.note ?? "—"}</td>
                    <td className="text-slate-500"><RelativeTime value={row.created_at} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      </div>

      {report && <ImportReportModal report={report} onClose={() => setReport(null)} />}
    </div>
  );
}

function ImportReportModal({ report, onClose }: { report: ImportReport; onClose: () => void }) {
  const nothingNew = report.imported === 0 && report.found > 0;
  return (
    <Modal
      wide
      title="Import complete"
      onClose={onClose}
      footer={<Button variant="primary" onClick={onClose}>Done</Button>}
    >
      <p className="font-mono text-xs text-slate-500">{report.source_path}</p>
      <p className="mt-1 text-xs text-slate-400">took {(report.duration_ms / 1000).toFixed(1)} s</p>

      <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Stat label="found" value={report.found} />
        <Stat label="imported" value={report.imported} tone="good" />
        <Stat label="duplicates skipped" value={report.duplicates_skipped} />
        <Stat label="quarantined" value={report.quarantined} tone={report.quarantined ? "warn" : undefined} />
      </div>

      {report.orphans_resolved > 0 && (
        <p className="mt-3 text-sm text-emerald-700 dark:text-emerald-400">
          {report.orphans_resolved} orphan{report.orphans_resolved === 1 ? "" : "s"} completed by this import.
        </p>
      )}

      {Object.keys(report.by_country).length > 0 && (
        <p className="mt-3 text-sm text-slate-600 dark:text-slate-300">
          <span className="text-slate-500">By country </span>
          {Object.entries(report.by_country)
            .map(([iso, count]) => `${iso.toUpperCase()} ${count}`)
            .join(" · ")}
        </p>
      )}

      {nothingNew && (
        <p className="mt-3 text-sm text-slate-600 dark:text-slate-300">
          Nothing new arrived — every item was already held or could not be paired.
        </p>
      )}

      {report.warnings.map((warning) => (
        <p key={warning} className="mt-2 text-sm text-amber-700 dark:text-amber-300">{warning}</p>
      ))}

      {!report.reconciles && (
        <p className="mt-2 text-sm font-medium text-rose-700 dark:text-rose-300">
          Counts do not reconcile. This is a bug — please report it.
        </p>
      )}

      <div className="mt-5 max-h-64 overflow-auto rounded border border-slate-200 dark:border-slate-800">
        <table className="w-full text-sm">
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
            {report.items.map((item, index) => (
              <tr key={index} className="h-8">
                <td className="px-3 font-mono text-xs text-slate-600 dark:text-slate-300">{item.phone_masked}</td>
                <td className="px-3">
                  <span
                    className={cx(
                      "text-xs font-medium",
                      item.outcome === "imported" && "text-emerald-700 dark:text-emerald-400",
                      item.outcome === "resolved" && "text-emerald-700 dark:text-emerald-400",
                      item.outcome === "duplicate" && "text-slate-500",
                      item.outcome === "quarantined" && "text-amber-700 dark:text-amber-400",
                    )}
                  >
                    {item.outcome}
                  </span>
                </td>
                <td className="px-3 text-xs text-slate-500">{item.detail}</td>
                <td className="px-3 text-xs uppercase text-slate-400">{item.country_iso ?? ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Modal>
  );
}

function Stat({ label, value, tone }: { label: string; value: number; tone?: "good" | "warn" }) {
  return (
    <div className="rounded border border-slate-200 px-3 py-2 dark:border-slate-800">
      <p
        className={cx(
          "text-xl font-semibold tabular-nums",
          tone === "good" && "text-emerald-700 dark:text-emerald-400",
          tone === "warn" && "text-amber-700 dark:text-amber-400",
          !tone && "text-slate-800 dark:text-slate-100",
        )}
      >
        {value}
      </p>
      <p className="text-xs text-slate-500">{label}</p>
    </div>
  );
}
