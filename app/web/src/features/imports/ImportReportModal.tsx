/**
 * One import, in full.
 *
 * The one modal this app opens that is not a confirmation (`docs/UI-UX.md` §1.6): the
 * operator asked for it, and it deserves to be read rather than noticed.
 *
 * Two things it now refuses to do:
 *
 * **Call an import "complete" when it was not.** Batch07 took in 62 and kept 5, and the
 * headline said *Import complete* over the number 57. Custody and admission are separate
 * (**D41**) and the headline is now the admission.
 *
 * **Let the per-file list contradict the tiles above it.** `Every file` is what the *copy*
 * did — it is written while the folder is being read, before Telegram has been asked about
 * anything — so on Batch07 it showed `Quarantined 0` under a tile reading `Refused 57`. Both
 * were right about different moments; only one of them said which moment it meant.
 */

import { useMemo, useState } from "react";
import { useQuery, type UseQueryResult } from "@tanstack/react-query";

import { api, type ImportReport, type ImportScan } from "../../api/client";
import { countryName } from "../../components/countries";
import { Flag } from "../../components/flag";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import {
  Button,
  Callout,
  EmptyState,
  Modal,
  Pill,
  Segmented,
  downloadFile,
  plural,
} from "../../components/ui";
import { HealthScan } from "./HealthScan";
import { emptyGroupSaid, reportGroupCounts, rowsLeftOutSaid } from "./manyFolders";
import { batchSaidAs } from "../../components/batchId";
import { BatchCard } from "./BatchCard";
import { whereTheyAre } from "./batchWords";
import { OUTCOME_LABEL, OUTCOME_TONE, elapsed, verdictOf } from "./vocabulary";
import { Tooltip } from "../../components/tooltip";
import { shortReason } from "../../components/format";
import { DataTable } from "../../components/table";
import { uniqueKeys } from "../../components/uniqueKeys";

export function ImportReportModal({
  report,
  scan,
  onClose,
  onRescan,
  rescanPending,
  onOpenAccounts,
}: {
  report: ImportReport;
  /** The health scan for *this* import. Polled by the caller so one query serves both the
   *  wizard and this dialog. */
  scan: UseQueryResult<ImportScan>;
  onClose: () => void;
  onRescan: () => void;
  rescanPending: boolean;
  /** Inventory on this batch's accounts: all of them, or one part of its card. */
  onOpenAccounts: (part?: string) => void;
}) {
  const [view, setView] = useState<"all" | "imported" | "duplicate" | "quarantined" | "refused">("all");
  const data = scan.data;
  /* What Telegram said *afterwards*.
     The rows below are written while the folder is being read, and the health scan refuses a
     session minutes later — so a number Telegram threw out still read "taken in · imported"
     here, and the page patched over it with a sentence pointing at another tab. The verdict
     is a query away, scoped to this import, and a row that was refused should say so itself.

     Since **D69** the answer comes from the accounts themselves: a refusal keeps the row and
     sets it aside under its fate, with Telegram's own sentence in the note. Before that it had
     to be read out of the quarantine table, because the row had been deleted. */
  const refused = useQuery({
    queryKey: ["refused", "import", report.import_id],
    queryFn: () =>
      api.accounts({
        import_id: report.import_id,
        disposition: ["dead", "banned"],
        page_size: 200,
      }),
  });
  const refusedBy = useMemo(
    () => new Map((refused.data?.items ?? []).map((row) => [row.phone_masked, row])),
    [refused.data],
  );
  const verdict = verdictOf(report, data);
  /* The report of a large import carries the rows that fit, those that need a person first
     (D264): a line for each file of a 40,000-pair folder was a table of forty thousand rows
     drawn at once. The counts above and on the groups are of the whole import. */
  const leftOut = rowsLeftOutSaid(report, "import");
  /* The server's count of the refused, not the size of the page of them fetched above: past
     200 the tab read *Refused 200* and *Taken in* was too many by the rest. */
  const groups = reportGroupCounts(report, refused.data?.total ?? refusedBy.size);
  /** Accounts this import created that still have no verdict — queued, leased, or left
   *  without one by a task that gave up. */
  const awaiting = data?.outcomes?.pending ?? 0;

  const items = useMemo(
    () =>
      report.items.filter((item) => {
        const wasRefused = refusedBy.has(item.phone_masked);
        if (view === "all") return true;
        if (view === "refused") return wasRefused;
        // A number Telegram threw out is not "taken in" any more, whatever the copy recorded
        // at the time, so it leaves that group rather than sitting in it wearing a green pill.
        if (view === "imported")
          return (item.outcome === "imported" || item.outcome === "resolved") && !wasRefused;
        return item.outcome === view;
      }),
    [report.items, view, refusedBy],
  );
  // Masked numbers repeat, and one number can leave two artefacts with one outcome.
  const keyOf = useMemo(() => uniqueKeys(items, (item) => `${item.phone_masked}:${item.outcome}`), [items]);

  /** Every way out of this window goes to Inventory, on this batch. */
  const open = (part?: string) => {
    onClose();
    onOpenAccounts(part);
  };

  return (
    <Modal
      width="lg"
      title={batchSaidAs(report.import_id)}
      subtitle={
        <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
          <span className="font-mono text-xs">{report.source_path}</span>
          <span className="text-faint">·</span>
          <span>copied in {elapsed(report.duration_ms)}</span>
        </span>
      }
      icon={<Icon.Imports size={16} {...ICON} />}
      onClose={onClose}
      /* Two buttons came off this bar (§184).
         *Download report (.csv)* exported the same rows the table below already draws, and a
         spreadsheet is not how anybody reads twelve lines. *Dead & broken* opened a tab that
         no longer exists: refused numbers are on Inventory and broken files are in this
         dialog, under **Broken**, a few centimetres below the button that used to point away
         from them. What is left is the two that go somewhere new. */
      footer={
        <>
          {(data?.admitted ?? report.imported) > 0 && (
            <Button onClick={() => open()}>
              <Icon.Inventory size={12} {...ICON} />
              Open in Inventory
            </Button>
          )}
          <Button variant="primary" onClick={onClose}>
            Done
          </Button>
        </>
      }
    >
      <BatchCard
        icon={verdict.icon}
        tone={verdict.tone}
        title={verdict.title}
        body={verdict.body}
        parts={whereTheyAre(data)}
        onOpen={open}
      />
      {/* A task that gave up leaves an account with no verdict and nothing in the queue: said,
          because nobody will be told otherwise (§243). */}
      {awaiting > 0 && data && data.pending === 0 && (
        <Callout tone="warn" compact className="mt-2">
          {awaiting} got no answer. Scan again asks for them
        </Callout>
      )}

      <div className="mt-3 space-y-2">
        {(report.duplicates_skipped > 0 || report.quarantined > 0 || report.orphans_resolved > 0) && (
          <p className="text-sm text-muted">
            {[
              report.duplicates_skipped > 0 && `${report.duplicates_skipped.toLocaleString("en-US")} already held, skipped`,
              report.quarantined > 0 && `${plural(report.quarantined, "file")} could not be paired or read, held aside`,
              report.orphans_resolved > 0 && `${plural(report.orphans_resolved, "waiting half-pair")} completed`,
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        )}
        {report.warnings.map((warning) => (
          <Callout key={warning} tone="warn" compact>
            {shortReason(warning)}
          </Callout>
        ))}
        {!report.reconciles && (
          <Callout tone="bad" compact>
            Counts do not reconcile: a bug to report
          </Callout>
        )}
      </div>

      {Object.keys(report.by_country).length > 0 && (
        <div className="mt-3 flex flex-wrap items-center gap-1.5">
          <span className="text-xs font-medium text-muted">
            Countries taken in
          </span>
          {Object.entries(report.by_country).map(([iso, count]) => (
            <Tooltip tip={countryName(iso)} key={iso}>
              <span
                className="inline-flex items-center gap-1 rounded bg-sunken px-1.5 py-0.5 text-xs text-muted ring-1 ring-line"
              >
                <Flag iso={iso} size={14} />
                {iso.toUpperCase()}
                <b className="font-mono tabular-nums text-ink">{count}</b>
              </span>
            </Tooltip>
          ))}
        </div>
      )}

      {/* ------------------------------------------------------------ the scan
          Driven by what the scan has to say, not by the copy count: an import whose accounts
          were all refused still has a scan worth reading, and after D41 the rows it created
          may no longer exist to be counted. */}
      {(report.imported > 0 || (data?.total ?? 0) > 0) && (
        <div className="mt-4">
          <HealthScan
            scan={data}
            error={scan.error}
            onRetry={() => scan.refetch()}
            fallbackTotal={report.imported}
            onRescan={onRescan}
            rescanPending={rescanPending}
            onOpenPart={open}
          />
        </div>
      )}

      {/* ------------------------------------------------------------ per file */}
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
        {/* As it was copied. A session Telegram refuses minutes later is in the card above, under
            *dead*, and under *Refused* here: its own line never changes. */}
        <p className="text-sm font-medium text-ink">Every file, as it arrived</p>
        <Segmented
          size="sm"
          value={view}
          onChange={setView}
          options={[
            { value: "all", label: "All", count: groups.all },
            /* Minus the ones Telegram threw out afterwards, so the badge agrees with the
               list it opens (`reportGroupCounts`). */
            { value: "imported", label: "Taken in", count: groups.imported },
            { value: "duplicate", label: "Already held", count: groups.duplicate },
            { value: "quarantined", label: "Broken", count: groups.quarantined },
            { value: "refused", label: "Refused", count: groups.refused },
          ].filter((one) => one.value === "all" || one.count > 0) as { value: typeof view; label: string; count: number }[]}
        />
      </div>

      {/* The spreadsheet came off this dialog as a button (§184) because it held the twelve
          lines the table already drew. It is offered here, and only here, when the table does
          not hold them all: forty thousand lines are what a spreadsheet is for. */}
      {leftOut && (
        <p className="mt-2 text-sm text-muted">
          {leftOut} ·{" "}
          <button
            type="button"
            className="text-accent hover:underline"
            onClick={() => downloadFile(api.importReportCsvUrl(report.import_id))}
          >
            Every row (.csv)
          </button>
        </p>
      )}

      {report.items.length === 0 ? (
        <p className="mt-2 rounded-control border border-line bg-sunken px-2.5 py-2 text-sm text-muted">
          No per-file detail for this import
        </p>
      ) : (
        <div className="mt-2 h-[300px] overflow-hidden rounded-control border border-line">
          <DataTable
            id="import-report-files"
            rows={items}
            getKey={keyOf}
            searchable={false}
            controls={false}
            empty={
              <EmptyState
                compact
                title={emptyGroupSaid(groups[view], report.items_left_out ?? 0, "import")}
              />
            }
            columns={[
              {
                key: "account",
                header: "Account",
                width: "210px",
                value: (item) => `${item.phone_masked} ${item.country_iso ? countryName(item.country_iso) : ""}`,
                render: (item) => (
                  <span className="flex min-w-0 items-center gap-2">
                    {item.country_iso ? (
                      <Tooltip tip={countryName(item.country_iso)}>
                        <span className="inline-flex">
                          <Flag iso={item.country_iso} size={16} />
                        </span>
                      </Tooltip>
                    ) : (
                      <span className="w-4" />
                    )}
                    <span className="truncate font-mono text-sm text-ink">{item.phone_masked}</span>
                  </span>
                ),
              },
              {
                key: "outcome",
                header: "Result",
                width: "124px",
                value: (item) => (refusedBy.get(item.phone_masked) ? "refused" : item.outcome),
                render: (item) =>
                  refusedBy.get(item.phone_masked) ? (
                    <Pill size="sm" kind="plain" value="refused" tone="bad" title="Taken in, then refused by Telegram" />
                  ) : (
                    <Pill
                      size="sm"
                      kind="plain"
                      value={OUTCOME_LABEL[item.outcome] ?? item.outcome}
                      tone={OUTCOME_TONE[item.outcome] ?? "neutral"}
                    />
                  ),
              },
              {
                key: "note",
                header: "Note",
                grow: true,
                value: (item) => refusedBy.get(item.phone_masked)?.notes ?? item.detail ?? "",
                render: (item) => {
                  const note = refusedBy.get(item.phone_masked)?.notes ?? item.detail ?? "";
                  return (
                    <Tooltip tip={note} whenClipped>
                      <span className="block truncate text-sm text-muted">{shortReason(note)}</span>
                    </Tooltip>
                  );
                },
              },
            ]}
          />
        </div>
      )}
    </Modal>
  );
}
