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
  Modal,
  Pill,
  Segmented,
  cx,
} from "../../components/ui";
import { HealthScan } from "./HealthScan";
import { OUTCOME_LABEL, OUTCOME_TONE, Tile, elapsed, verdictOf } from "./vocabulary";
import { Tooltip } from "../../components/tooltip";

export function ImportReportModal({
  report,
  scan,
  onClose,
  onRescan,
  rescanPending,
  onOpenAccounts,
  onOpenRefused,
  onOpenTwofaWaiting,
  onOpenWall,
}: {
  report: ImportReport;
  /** The health scan for *this* import. Polled by the caller so one query serves both the
   *  wizard and this dialog. */
  scan: UseQueryResult<ImportScan>;
  onClose: () => void;
  onRescan: () => void;
  rescanPending: boolean;
  onOpenAccounts: () => void;
  onOpenRefused: () => void;
  onOpenTwofaWaiting: () => void;
  onOpenWall: () => void;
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

  const tone = {
    good: "border-good-soft bg-good-soft text-good",
    warn: "border-warn-soft bg-warn-soft text-warn",
    bad: "border-bad-soft bg-bad-soft text-bad",
    neutral: "border-line bg-sunken text-muted",
  }[verdict.tone];

  return (
    <Modal
      width="xl"
      title={verdict.title}
      subtitle={
        <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
          <span className="font-mono text-xs">{report.source_path}</span>
          <span className="text-faint">·</span>
          <span>#{report.import_id}</span>
          <span className="text-faint">·</span>
          <span>{elapsed(report.duration_ms)}</span>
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
            <Button
              onClick={() => {
                onClose();
                onOpenAccounts();
              }}
            >
              <Icon.Inventory size={12} {...ICON} />
              Open these accounts
            </Button>
          )}
          <Button variant="primary" onClick={onClose}>
            Done
          </Button>
        </>
      }
    >
      {/* --------------------------------------------------------- the verdict */}
      <div className={cx("flex items-start gap-3 rounded-[8px] border px-3 py-2.5", tone)}>
        <span className="mt-px shrink-0">{verdict.icon}</span>
        <div className="min-w-0 flex-1">
          <p className="text-base font-semibold">{verdict.title}</p>
          <p className="mt-0.5 text-sm leading-relaxed opacity-90">{verdict.body}</p>
        </div>
      </div>

      {/* ---------------------------------------------------------- the counts
          Custody on the left, admission on the right (**D41**). "Imported 7" was the wrong
          headline: it counted files copied, while three of the seven were already sold and
          four could not be dialled at all. */}
      <div className="mt-3 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
        <Tile label="Taken in" value={report.found} sub="pairs copied into the vault" />
        <Tile
          label="Admitted"
          value={data ? data.admitted : report.imported}
          tone={(data ? data.admitted : report.imported) > 0 ? "good" : "faint"}
          sub="Telegram accepted them"
        />
        <Tile
          label="Refused by Telegram"
          value={data?.rejected ?? 0}
          tone={data?.rejected ? "warn" : "faint"}
          // Since D69 they are rows, not filenames: set aside as dead, with Telegram's own
          // sentence on each, in Inventory where the operator can read and re-verify them.
          sub="set aside as dead, with the verdict"
        />
        {/* Keyed on accounts with **no verdict**, not on the depth of the queue.
            `scan.pending` counts queued and leased verify tasks, so the moment the last task
            finished the tile flipped to "Already held 0" while four accounts still had nothing
            to show for themselves — a task that goes DEAD without answering leaves an account
            waiting for ever and drains the queue on its way out. `outcomes.pending` is the
            question the label asks: who has not been proved? */}
        <Tile
          label={awaiting > 0 ? "Awaiting proof" : "Already held"}
          value={awaiting > 0 ? awaiting : report.duplicates_skipped}
          tone={awaiting > 0 ? "accent" : report.duplicates_skipped ? "neutral" : "faint"}
          sub={
            awaiting > 0
              ? data && data.pending > 0
                ? "still being dialled"
                : "no verdict — scan again"
              : "skipped, not an error"
          }
        />
      </div>

      <div className="mt-3 space-y-2">
        {report.quarantined > 0 && (
          <p className="text-sm text-muted">
            {report.quarantined} file{report.quarantined === 1 ? "" : "s"} could not be paired or read
            while the folder was being copied and {report.quarantined === 1 ? "is" : "are"} held in
            quarantine.
          </p>
        )}
        {report.orphans_resolved > 0 && (
          <Callout tone="good" compact>
            {report.orphans_resolved} orphan{report.orphans_resolved === 1 ? "" : "s"} completed by
            this import — a half-pair that had been waiting found its other half.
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

      {Object.keys(report.by_country).length > 0 && (
        <div className="mt-3 flex flex-wrap items-center gap-1.5">
          <span className="text-xs font-semibold uppercase tracking-[0.05em] text-faint">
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
            fallbackTotal={report.imported}
            onRescan={onRescan}
            rescanPending={rescanPending}
            onOpenAccounts={onOpenAccounts}
            onOpenTwofaWaiting={() => {
              onClose();
              onOpenTwofaWaiting();
            }}
            onOpenWall={() => {
              onClose();
              onOpenWall();
            }}
          />
        </div>
      )}

      {/* ------------------------------------------------------------ per file */}
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <p className="text-sm font-semibold uppercase tracking-[0.05em] text-faint">
            Every file, as it arrived
          </p>
          {/* The list is written while the folder is being read. A session Telegram refuses is
              quarantined minutes later by the health scan and never changes its line here —
              which is why this used to show "Quarantined 0" beneath a tile reading 57. */}
          <p className="mt-0.5 text-xs text-muted">
            Every artefact in the folder, what the copy did with it, and what Telegram said
            when it was dialled.
            {(data?.rejected ?? 0) > 0 && (
              <>
                {" "}
                {data?.rejected} {data?.rejected === 1 ? "was" : "were"} refused{" "}
                <em>afterwards</em> — marked below, and on{" "}
                <button
                  type="button"
                  className="text-accent hover:underline"
                  onClick={() => {
                    onClose();
                    onOpenRefused();
                  }}
                >
                  Inventory → Dead
                </button>
                .
              </>
            )}
          </p>
        </div>
        <Segmented
          size="sm"
          value={view}
          onChange={setView}
          options={[
            { value: "all", label: "All", count: report.items.length },
            {
              value: "imported",
              label: "Taken in",
              /* Minus the ones Telegram threw out afterwards, so the badge agrees with the
                 list it opens. `report.imported` is what the *copy* did and never changes;
                 the group is what is still standing. */
              count: Math.max(0, report.imported - refusedBy.size),
            },
            { value: "duplicate", label: "Already held", count: report.duplicates_skipped },
            { value: "quarantined", label: "Broken", count: report.quarantined },
            ...(refusedBy.size > 0
              ? [{ value: "refused" as const, label: "Refused", count: refusedBy.size }]
              : []),
          ]}
        />
      </div>

      {report.items.length === 0 ? (
        <p className="mt-2 rounded-[6px] border border-line bg-sunken px-2.5 py-2 text-sm text-muted">
          No per-file detail was recorded for this import.
        </p>
      ) : (
        <div className="scroll-area mt-2 max-h-60 rounded-[6px] border border-line">
          <table className="w-full border-collapse">
            <thead className="thead sticky top-0 z-10">
              <tr>
                <th className="border-b border-line px-3 py-1.5 text-left">Number</th>
                <th className="w-[124px] border-b border-line px-3 py-1.5 text-left">Outcome</th>
                <th className="border-b border-line px-3 py-1.5 text-left">Note</th>
                <th className="w-[150px] border-b border-line px-3 py-1.5 text-left">Country</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item, index) => (
                <tr key={index} className="row-hover border-b border-line last:border-0">
                  <td className="px-3 py-1 font-mono text-xs">{item.phone_masked}</td>
                  <td className="px-3 py-1">
                    {refusedBy.get(item.phone_masked) ? (
                      <Pill
                        size="sm"
                        kind="plain"
                        value="refused"
                        tone="bad"
                        title="Taken in by the copy, then refused by Telegram when it was dialled."
                      />
                    ) : (
                      <Pill
                        size="sm"
                        kind="plain"
                        value={OUTCOME_LABEL[item.outcome] ?? item.outcome}
                        tone={OUTCOME_TONE[item.outcome] ?? "neutral"}
                      />
                    )}
                  </td>
                  {/* Telegram's own words where it refused; the import's line otherwise. A note
                      is one line per thing that happened (§198), and since §240 the first line
                      may be the import's own — so the breaks are kept, not collapsed into one
                      run-on sentence. */}
                  <td className="whitespace-pre-line px-3 py-1 text-xs text-muted">
                    {refusedBy.get(item.phone_masked)?.notes ?? item.detail}
                  </td>
                  <td className="px-3 py-1 text-xs text-muted">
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
                  <td colSpan={4} className="px-3 py-4 text-center text-sm text-faint">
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
