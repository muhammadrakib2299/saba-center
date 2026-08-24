/**
 * Imports — take delivery, and know exactly what arrived.
 *
 * One pair at a time, never in bulk: a folder with one broken file still imports the other
 * ninety-nine, and the broken one is named rather than swallowed (**B1**). Duplicates are a
 * normal outcome, not an error — re-running over the same folder is safe, and is the usual
 * way to pick up a partial delivery.
 *
 * The completion report is a modal because it is the one moment that must be *read* rather
 * than noticed. Its counts always reconcile; when they do not it says so, because a silent
 * arithmetic error in an inventory system is the worst kind.
 */

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError, type ImportReport, type ImportSummary, type QuarantineItem } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { useToast } from "../../components/toast";
import {
  Button,
  EmptyState,
  Field,
  Grid,
  Modal,
  Page,
  PageFill,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  Stat,
  Tabs,
  cx,
  inputClass,
  useTicker,
} from "../../components/ui";

export function ImportsPage() {
  useTicker(60_000);
  const queryClient = useQueryClient();
  const toast = useToast();

  const [path, setPath] = useState("");
  const [note, setNote] = useState("");
  const [taskId, setTaskId] = useState<number | null>(null);
  const [report, setReport] = useState<ImportReport | null>(null);
  const [problem, setProblem] = useState<ApiError | null>(null);
  const [tab, setTab] = useState<"history" | "quarantine">("history");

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
      ["imports", "quarantine", "accounts", "account-stats", "notifications"].forEach((key) =>
        queryClient.invalidateQueries({ queryKey: [key] }),
      );
      toast.success(
        "Import finished",
        `${loaded.imported} imported · ${loaded.duplicates_skipped} already held${loaded.quarantined ? ` · ${loaded.quarantined} quarantined` : ""}`,
      );
    });
  }, [task.data, queryClient, toast]);

  const running = taskId !== null && task.data?.state !== "done";

  const historyColumns: Column<ImportSummary>[] = [
    {
      key: "when",
      header: "When",
      width: "96px",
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
      header: "Found",
      width: "64px",
      align: "right",
      sortable: true,
      value: (row) => row.found_pairs,
    },
    {
      key: "imported",
      header: "Imported",
      width: "76px",
      align: "right",
      sortable: true,
      value: (row) => row.imported,
      render: (row) => <span className="font-medium text-good">{row.imported}</span>,
    },
    {
      key: "duplicates",
      header: "Held already",
      width: "94px",
      align: "right",
      sortable: true,
      value: (row) => row.duplicates_skipped,
      render: (row) => <span className="text-muted">{row.duplicates_skipped}</span>,
      hideBelow: "md",
    },
    {
      key: "quarantined",
      header: "Quarantined",
      width: "94px",
      align: "right",
      sortable: true,
      value: (row) => row.quarantined,
      render: (row) => (
        <span className={row.quarantined ? "font-medium text-warn" : "text-faint"}>
          {row.quarantined}
        </span>
      ),
    },
    {
      key: "resolved",
      header: "Resolved",
      width: "78px",
      align: "right",
      value: (row) => row.orphans_resolved,
      render: (row) => <span className="text-muted">{row.orphans_resolved || "—"}</span>,
      hideBelow: "lg",
    },
    {
      key: "report",
      header: "",
      width: "72px",
      align: "right",
      render: (row) => (
        <Button
          size="sm"
          variant="ghost"
          onClick={(event) => {
            event.stopPropagation();
            api.importReport(row.id).then(setReport);
          }}
        >
          Report
        </Button>
      ),
    },
  ];

  const quarantineColumns: Column<QuarantineItem>[] = [
    {
      key: "reason",
      header: "Reason",
      width: "150px",
      filter: "select",
      value: (row) => row.reason,
      render: (row) => <Pill value={row.reason} kind="plain" tone="warn" />,
    },
    {
      key: "file",
      header: "File",
      filter: "text",
      value: (row) => row.filename,
      render: (row) => <span className="font-mono text-[11px]">{row.filename}</span>,
    },
    {
      key: "phone",
      header: "Number",
      width: "132px",
      value: (row) => row.phone_masked ?? "",
      render: (row) => (
        <span className="font-mono text-[11px] text-muted">{row.phone_masked ?? "—"}</span>
      ),
    },
    {
      key: "note",
      header: "Note",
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
        subtitle="Point at any local folder of .session and .json pairs. Files are copied, never moved, and re-running over the same folder is safe."
      />

      <PageFill>
        <div className="grid h-full min-h-0 grid-rows-[auto_minmax(0,1fr)] gap-3">
          <Panel title="Take delivery" icon={<Icon.Imports size={13} {...ICON} />} rise={1}>
            <div className="flex flex-wrap items-end gap-2.5">
              <div className="min-w-[280px] flex-1">
                <Field label="Folder" hint="e.g. D:\SB Pro\TG AC - Session & Json">
                  <input
                    className={cx(inputClass, "font-mono text-[11.5px]")}
                    value={path}
                    placeholder="D:\…"
                    onChange={(event) => setPath(event.target.value)}
                    onKeyDown={(event) =>
                      event.key === "Enter" && path && !running && start.mutate()
                    }
                  />
                </Field>
              </div>
              <div className="w-[200px]">
                <Field label="Note (optional)">
                  <input
                    className={inputClass}
                    value={note}
                    placeholder="delivery 19 Aug"
                    onChange={(event) => setNote(event.target.value)}
                  />
                </Field>
              </div>
              <Button
                variant="primary"
                loading={start.isPending || running}
                disabled={!path}
                onClick={() => start.mutate()}
              >
                <Icon.Imports size={12} {...ICON} />
                {running ? "Importing" : "Import"}
              </Button>
            </div>

            {running && (
              <p className="mt-2 flex items-center gap-1.5 text-[11.5px] text-muted">
                <Icon.Spinner size={12} {...ICON} className="animate-spin" />
                Reading one pair at a time — duplicates skipped, broken artefacts quarantined,
                and nothing in the source folder modified.
              </p>
            )}

            {problem && (
              <p className="mt-2 flex items-start gap-1.5 rounded-[7px] bg-bad-soft px-2.5 py-2 text-[12px] text-bad">
                <Icon.Alert size={12} {...ICON} className="mt-px shrink-0" />
                <span>
                  {problem.problem.detail}{" "}
                  <span className="font-mono text-[11px]">({problem.code})</span>
                </span>
              </p>
            )}
            {task.data?.state === "dead" && (
              <p className="mt-2 flex items-start gap-1.5 rounded-[7px] bg-bad-soft px-2.5 py-2 text-[12px] text-bad">
                <Icon.Alert size={12} {...ICON} className="mt-px shrink-0" />
                {task.data.last_error}
              </p>
            )}
          </Panel>

          <Panel fill bodyClassName="p-0" rise={2}>
            <Tabs
              value={tab}
              onChange={setTab}
              tabs={[
                {
                  value: "history",
                  label: "History",
                  icon: <Icon.History size={12} {...ICON} />,
                  count: imports.data?.length ?? 0,
                },
                {
                  value: "quarantine",
                  label: "Quarantine",
                  icon: <Icon.Alert size={12} {...ICON} />,
                  count: quarantine.data?.length ?? 0,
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
                  onRowClick={(row) => api.importReport(row.id).then(setReport)}
                  rowTone={(row) => (row.quarantined ? "warn" : undefined)}
                  dense
                  empty={
                    <EmptyState
                      title="Nothing imported yet"
                      hint="Point the box above at a folder and every readable pair becomes an account."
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
                  empty={
                    <EmptyState
                      title="Nothing in quarantine"
                      hint="Orphans and unreadable files would appear here. An orphan session with no sidecar is often the residue of a completed sale, not a broken file."
                      icon={<Icon.Ok size={16} {...ICON} />}
                    />
                  }
                />
              )}
            </div>
          </Panel>
        </div>
      </PageFill>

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
      icon={<Icon.Check size={16} {...ICON} />}
      onClose={onClose}
      footer={
        <Button variant="primary" onClick={onClose}>
          Done
        </Button>
      }
    >
      <p className="text-[11px] text-faint">took {(report.duration_ms / 1000).toFixed(1)} s</p>

      <div className="mt-2.5">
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
        <p className="mt-2.5 flex items-center gap-1.5 rounded-[7px] bg-good-soft px-2.5 py-2 text-[12px] text-good">
          <Icon.Check size={13} {...ICON} className="shrink-0" />
          {report.orphans_resolved} orphan{report.orphans_resolved === 1 ? "" : "s"} completed by
          this import.
        </p>
      )}

      {Object.keys(report.by_country).length > 0 && (
        <p className="mt-2.5 text-[12px] text-ink">
          <span className="text-muted">By country </span>
          {Object.entries(report.by_country)
            .map(([iso, count]) => `${iso.toUpperCase()} ${count}`)
            .join(" · ")}
        </p>
      )}

      {nothingNew && (
        <p className="mt-2.5 flex gap-1.5 rounded-[7px] bg-sunken px-2.5 py-2 text-[12px] text-muted">
          <Icon.Info size={13} {...ICON} className="mt-px shrink-0 text-faint" />
          Nothing new arrived — every item was already held or could not be paired. That is a
          normal result for a folder you have imported before.
        </p>
      )}

      {report.warnings.map((warning) => (
        <p
          key={warning}
          className="mt-2 flex gap-1.5 rounded-[7px] bg-warn-soft px-2.5 py-2 text-[12px] text-warn"
        >
          <Icon.Alert size={13} {...ICON} className="mt-px shrink-0" />
          {warning}
        </p>
      ))}

      {!report.reconciles && (
        <p className="mt-2 flex gap-1.5 rounded-[7px] bg-bad-soft px-2.5 py-2 text-[12px] font-medium text-bad">
          <Icon.Alert size={13} {...ICON} className="mt-px shrink-0" />
          Counts do not reconcile. This is a bug — please report it.
        </p>
      )}

      {report.items.length === 0 ? (
        <p className="mt-3 rounded-[8px] border border-line bg-sunken px-2.5 py-2 text-[11.5px] text-muted">
          No per-file detail was recorded for this import.
        </p>
      ) : (
        <div className="scroll-area mt-3 max-h-60 rounded-[8px] border border-line">
          <table className="w-full border-collapse">
            <thead className="thead sticky top-0">
              <tr>
                <th className="border-b border-line px-2.5 py-1.5 text-left">Number</th>
                <th className="w-[104px] border-b border-line px-2.5 py-1.5 text-left">Outcome</th>
                <th className="border-b border-line px-2.5 py-1.5 text-left">Detail</th>
                <th className="w-[56px] border-b border-line px-2.5 py-1.5 text-left">Country</th>
              </tr>
            </thead>
            <tbody>
              {report.items.map((item, index) => (
                <tr key={index} className="row-hover border-b border-line last:border-0">
                  <td className="px-2.5 py-1 font-mono text-[11px]">{item.phone_masked}</td>
                  <td className="px-2.5 py-1">
                    <span
                      className={cx(
                        "text-[11px] font-semibold",
                        (item.outcome === "imported" || item.outcome === "resolved") &&
                          "text-good",
                        item.outcome === "duplicate" && "text-muted",
                        item.outcome === "quarantined" && "text-warn",
                      )}
                    >
                      {item.outcome}
                    </span>
                  </td>
                  <td className="px-2.5 py-1 text-[11px] text-muted">{item.detail}</td>
                  <td className="px-2.5 py-1 text-[11px] uppercase text-faint">
                    {item.country_iso ?? ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Modal>
  );
}
