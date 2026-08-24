/**
 * Imports — take delivery, and know exactly what arrived.
 *
 * One pair at a time, never in bulk: a folder with one broken file still imports the other
 * ninety-nine, and the broken one is named rather than swallowed (**B1**). Duplicates are a
 * normal outcome, not an error — re-running over the same folder is safe and is the usual
 * way to pick up a partial delivery.
 *
 * The completion report is a modal because it is the one moment that must be *read* rather
 * than noticed. Its counts always reconcile; when they do not, it says so, because a
 * silent arithmetic error in an inventory system is the worst kind.
 */

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError, type ImportReport } from "../../api/client";
import * as Icon from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  EmptyState,
  Field,
  Grid,
  Modal,
  Page,
  PageBody,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  SkeletonRows,
  Stat,
  Td,
  Th,
  cx,
  inputClass,
} from "../../components/ui";

export function ImportsPage() {
  const queryClient = useQueryClient();
  const toast = useToast();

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
      toast.success(
        "Import finished",
        `${loaded.imported} imported · ${loaded.duplicates_skipped} already held${loaded.quarantined ? ` · ${loaded.quarantined} quarantined` : ""}`,
      );
    });
  }, [task.data, queryClient, toast]);

  const running = taskId !== null && task.data?.state !== "done";

  return (
    <Page>
      <PageHeader
        title="Imports"
        icon={<Icon.Upload size={18} />}
        subtitle="Point at any local folder of .session and .json pairs. Files are copied, never moved, and re-running over the same folder is safe."
      />

      <PageBody className="space-y-4">
        <Panel title="Take delivery" icon={<Icon.Upload size={14} />}>
          <div className="grid gap-3 sm:grid-cols-[1fr_240px]">
            <Field label="Folder" hint="e.g. D:\SB Pro\TG AC - Session & Json">
              <input
                className={cx(inputClass, "font-mono text-[12px]")}
                value={path}
                placeholder="D:\…"
                onChange={(event) => setPath(event.target.value)}
                onKeyDown={(event) => event.key === "Enter" && path && !running && start.mutate()}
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
            <Button
              variant="primary"
              loading={start.isPending || running}
              disabled={!path}
              onClick={() => start.mutate()}
            >
              <Icon.Upload size={13} />
              {running ? "Importing" : "Import"}
            </Button>
            {running && (
              <span className="text-[12.5px] text-muted">
                Reading one pair at a time — duplicates are skipped, broken artefacts are
                quarantined, and nothing in the source folder is modified.
              </span>
            )}
          </div>

          {problem && (
            <p className="mt-3 flex items-start gap-2 rounded-[8px] bg-bad-soft px-3 py-2 text-[12.5px] text-bad">
              <Icon.Alert size={14} className="mt-px shrink-0" />
              <span>
                {problem.problem.detail}{" "}
                <span className="font-mono text-[11.5px]">({problem.code})</span>
              </span>
            </p>
          )}
          {task.data?.state === "dead" && (
            <p className="mt-3 flex items-start gap-2 rounded-[8px] bg-bad-soft px-3 py-2 text-[12.5px] text-bad">
              <Icon.Alert size={14} className="mt-px shrink-0" />
              {task.data.last_error}
            </p>
          )}
        </Panel>

        <Panel
          title="History"
          icon={<Icon.Clock size={14} />}
          loading={imports.isLoading}
          busy={imports.isFetching}
          error={imports.error}
          onRetry={() => imports.refetch()}
          skeleton={<SkeletonRows rows={4} cols={6} />}
          bodyClassName="p-0"
        >
          {(imports.data?.length ?? 0) === 0 ? (
            <EmptyState
              title="Nothing imported yet"
              hint="Point the box above at a folder and every readable pair becomes an account."
              icon={<Icon.Upload size={20} />}
              compact
            />
          ) : (
            <table className="w-full border-collapse">
              <thead className="thead">
                <tr>
                  <Th width="100px">When</Th>
                  <Th>Source</Th>
                  <Th align="right" width="70px">
                    Found
                  </Th>
                  <Th align="right" width="80px">
                    Imported
                  </Th>
                  <Th align="right" width="90px">
                    Duplicates
                  </Th>
                  <Th align="right" width="100px">
                    Quarantined
                  </Th>
                  <Th align="right" width="80px">
                    Resolved
                  </Th>
                  <Th width="80px" />
                </tr>
              </thead>
              <tbody>
                {(imports.data ?? []).map((row) => (
                  <tr key={row.id} className="row-hover">
                    <Td className="text-muted">
                      <RelativeTime value={row.started_at} />
                    </Td>
                    <Td className="max-w-md truncate font-mono text-[11.5px]" title={row.source_path}>
                      {row.source_path}
                      {row.operator_note && (
                        <span className="ml-2 font-sans text-faint">— {row.operator_note}</span>
                      )}
                    </Td>
                    <Td align="right">{row.found_pairs}</Td>
                    <Td align="right" className="font-medium text-good">
                      {row.imported}
                    </Td>
                    <Td align="right" className="text-muted">
                      {row.duplicates_skipped}
                    </Td>
                    <Td align="right" className={row.quarantined ? "text-warn" : "text-faint"}>
                      {row.quarantined}
                    </Td>
                    <Td align="right" className="text-muted">
                      {row.orphans_resolved || "—"}
                    </Td>
                    <Td align="right">
                      <Button
                        variant="ghost"
                        onClick={() => api.importReport(row.id).then(setReport)}
                      >
                        Report
                      </Button>
                    </Td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>

        <Panel
          title="Quarantine"
          icon={<Icon.Alert size={14} />}
          hint="artefacts that could not become accounts"
          loading={quarantine.isLoading}
          busy={quarantine.isFetching}
          error={quarantine.error}
          onRetry={() => quarantine.refetch()}
          skeleton={<SkeletonRows rows={3} cols={5} />}
          bodyClassName="p-0"
          footer="An orphan session with no sidecar is often the residue of a completed sale, not a broken file."
        >
          {(quarantine.data?.length ?? 0) === 0 ? (
            <EmptyState
              title="Nothing in quarantine"
              hint="Orphans and unreadable files would appear here."
              icon={<Icon.Check size={20} />}
              compact
            />
          ) : (
            <table className="w-full border-collapse">
              <thead className="thead">
                <tr>
                  <Th width="150px">Reason</Th>
                  <Th>File</Th>
                  <Th width="140px">Number</Th>
                  <Th>Note</Th>
                  <Th width="110px">When</Th>
                </tr>
              </thead>
              <tbody>
                {(quarantine.data ?? []).map((row) => (
                  <tr key={row.id} className="row-hover">
                    <Td>
                      <Pill value={row.reason} kind="plain" tone="warn" />
                    </Td>
                    <Td className="font-mono text-[11.5px]">{row.filename}</Td>
                    <Td className="font-mono text-[11.5px] text-muted">
                      {row.phone_masked ?? "—"}
                    </Td>
                    <Td className="text-muted">{row.note ?? "—"}</Td>
                    <Td className="text-muted">
                      <RelativeTime value={row.created_at} />
                    </Td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>
      </PageBody>

      {report && <ImportReportModal report={report} onClose={() => setReport(null)} />}
    </Page>
  );
}

function ImportReportModal({ report, onClose }: { report: ImportReport; onClose: () => void }) {
  const nothingNew = report.imported === 0 && report.found > 0;

  return (
    <Modal
      width="lg"
      title="Import complete"
      subtitle={report.source_path}
      icon={<Icon.Check size={17} />}
      onClose={onClose}
      footer={
        <Button variant="primary" onClick={onClose}>
          Done
        </Button>
      }
    >
      <p className="text-[11.5px] text-faint">
        took {(report.duration_ms / 1000).toFixed(1)} s
      </p>

      <div className="mt-3">
        <Grid cols={4}>
          <Stat label="Found" value={report.found} />
          <Stat label="Imported" value={report.imported} tone="good" />
          <Stat label="Already held" value={report.duplicates_skipped} />
          <Stat
            label="Quarantined"
            value={report.quarantined}
            tone={report.quarantined ? "warn" : "neutral"}
          />
        </Grid>
      </div>

      {report.orphans_resolved > 0 && (
        <p className="mt-3 flex items-center gap-2 rounded-[8px] bg-good-soft px-3 py-2 text-[12.5px] text-good">
          <Icon.Check size={14} className="shrink-0" />
          {report.orphans_resolved} orphan{report.orphans_resolved === 1 ? "" : "s"} completed by
          this import.
        </p>
      )}

      {Object.keys(report.by_country).length > 0 && (
        <p className="mt-3 text-[12.5px] text-ink">
          <span className="text-muted">By country </span>
          {Object.entries(report.by_country)
            .map(([iso, count]) => `${iso.toUpperCase()} ${count}`)
            .join(" · ")}
        </p>
      )}

      {nothingNew && (
        <p className="mt-3 flex gap-2 rounded-[8px] bg-sunken px-3 py-2 text-[12.5px] text-muted">
          <Icon.Info size={14} className="mt-px shrink-0 text-faint" />
          Nothing new arrived — every item was already held or could not be paired. That is a
          normal result for a folder you have imported before.
        </p>
      )}

      {report.warnings.map((warning) => (
        <p
          key={warning}
          className="mt-2 flex gap-2 rounded-[8px] bg-warn-soft px-3 py-2 text-[12.5px] text-warn"
        >
          <Icon.Alert size={14} className="mt-px shrink-0" />
          {warning}
        </p>
      ))}

      {!report.reconciles && (
        <p className="mt-2 flex gap-2 rounded-[8px] bg-bad-soft px-3 py-2 text-[12.5px] font-medium text-bad">
          <Icon.Alert size={14} className="mt-px shrink-0" />
          Counts do not reconcile. This is a bug — please report it.
        </p>
      )}

      {report.items.length === 0 ? (
        <p className="mt-4 rounded-[8px] border border-line bg-sunken px-3 py-2.5 text-[12px] text-muted">
          No per-file detail was recorded for this import.
        </p>
      ) : (
      <div className="mt-4 max-h-64 overflow-auto rounded-[8px] border border-line">
        <table className="w-full border-collapse">
          <thead className="thead">
            <tr>
              <Th width="140px">Number</Th>
              <Th width="110px">Outcome</Th>
              <Th>Detail</Th>
              <Th width="60px">Country</Th>
            </tr>
          </thead>
          <tbody>
            {report.items.map((item, index) => (
              <tr key={index} className="row-hover">
                <Td className="font-mono text-[11.5px]">{item.phone_masked}</Td>
                <Td>
                  <span
                    className={cx(
                      "text-[11.5px] font-semibold",
                      (item.outcome === "imported" || item.outcome === "resolved") && "text-good",
                      item.outcome === "duplicate" && "text-muted",
                      item.outcome === "quarantined" && "text-warn",
                    )}
                  >
                    {item.outcome}
                  </span>
                </Td>
                <Td className="text-[11.5px] text-muted">{item.detail}</Td>
                <Td className="text-[11.5px] uppercase text-faint">{item.country_iso ?? ""}</Td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      )}
    </Modal>
  );
}
