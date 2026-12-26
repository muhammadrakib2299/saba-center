/**
 * Importing accounts, the whole of it, in one panel that changes what it is showing.
 *
 *   Folder → Pre-scan → Import → Health scan
 *
 * Every step is a fact the server already publishes. The review is the pre-scan's answer, not a
 * step (D270), and there is no separate confirm: an import copies and never moves (**B20**) and
 * duplicates are a normal outcome (**B1**), so there is nothing to be sure about that the review
 * does not already say. The pre-scan can be skipped; the same checks run either way.
 *
 * **Several folders** (D264). The folder box takes one path a line. One folder walks the rail as it
 * always did; several are pre-scanned into a table (`BatchReview`) and imported as a queue, one
 * import each in the order typed, which the page draws under this panel (`ImportQueue`).
 */

import { useRef, useState } from "react";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import {
  Button,
  Callout,
  Field,
  Pill,
  Progress,
  cx,
  dayLabel,
  inputClass,
  plural,
  useArrivals,
} from "../../components/ui";
import { batchId } from "../../components/batchId";
import { BatchCard } from "./BatchCard";
import { BatchReview } from "./BatchReview";
import { STEPS, stepOf, whereTheyAre, worthOffering } from "./batchWords";
import { HealthScan } from "./HealthScan";
import { prescanSaid } from "./manyFolders";
import { PreviewReview } from "./PreviewReview";
import type { Stage } from "./useImportRun";
import type { useImportRun } from "./useImportRun";
import {
  OUTCOME_LABEL,
  OUTCOME_TONE,
  Outcome,
  problemDetail,
  verdictOf,
} from "./vocabulary";
import { Tooltip } from "../../components/tooltip";
import { Stepper } from "../../components/stepper";
import { bytes, shortReason } from "../../components/format";
import { useOnAServer } from "../account/session";
import { entriesFromFileList, readDroppedEntries, type UploadEntry } from "./dropFiles";

type Run = ReturnType<typeof useImportRun>;

/* ==================================================================== the rail */

function StepRail({ stage }: { stage: Stage }) {
  return (
    <div className="border-b border-line bg-sunken px-3 py-2">
      <Stepper steps={STEPS.map((label) => ({ label }))} current={stepOf(stage)} />
    </div>
  );
}

/* ================================================================== the wizard */

/** Inventory, on this batch's accounts: all of them, or one part of its card. */
type OpenAccounts = (importId: number, part?: string) => void;

export function ImportWizard({ run, onOpenAccounts }: { run: Run; onOpenAccounts: OpenAccounts }) {
  const { stage } = run;
  return (
    <>
      <StepRail stage={stage} />
      {/* The step scrolls and the rail does not: the review and the health scan can both grow past
          a laptop screen, and the history under them must not be pushed off it to make room. */}
      <div className="scroll-area max-h-[min(56vh,620px)] p-3 sm:p-4">
        {stage === "source" && <SourceStep run={run} onOpenAccounts={onOpenAccounts} />}
        {stage === "prescan" && !run.many && <PrescanStep run={run} />}
        {(stage === "prescan" || stage === "review") && run.many && <BatchReview run={run} />}
        {stage === "review" && !run.many && run.preview && (
          <PreviewReview
            preview={run.preview}
            stale={run.pathChanged}
            busy={run.start.isPending}
            onImport={() => run.start.mutate()}
            onBack={run.reset}
          />
        )}
        {stage === "importing" && <ImportingStep run={run} />}
        {(stage === "health" || stage === "done") && <AfterStep run={run} onOpenAccounts={onOpenAccounts} />}
        {run.problem !== null && stage !== "review" && (
          <Callout tone="bad" compact className="mt-3">
            {problemDetail(run.problem)}
          </Callout>
        )}
      </div>
    </>
  );
}

/* ------------------------------------------------------------------ 1 · folder */

/** Recent folders shown before *More*: a row of them, not a page. */
const RECENT_SHOWN = 4;

function SourceStep({ run, onOpenAccounts }: { run: Run; onOpenAccounts: OpenAccounts }) {
  // More folders than one request takes are said here, before any of them is read.
  const ready = run.folders.length > 0 && run.tooMany === null;
  const several = run.folders.length > 1;
  const recent = worthOffering(run.recent.data ?? []);
  // The copy on a server (D125) cannot open a folder on the operator's PC: the path box there
  // could only ever answer "could not be opened" (twice on 2026-11-18). The upload box below
  // is the way in, so on a server it is the only one offered.
  const onAServer = useOnAServer();
  const [allRecent, setAllRecent] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [readingDrop, setReadingDrop] = useState(false);
  const zipInput = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);
  const uploadEntries = (entries: UploadEntry[]) => {
    if (entries.length > 0) run.uploadDelivery.mutate(entries);
  };

  return (
    <div className="flex flex-col gap-3">
      {run.finished !== null && (
        <FinishedCard run={run} onOpenAccounts={onOpenAccounts} />
      )}
      {run.refused.length > 0 && (
        <Callout
          tone="warn"
          compact
          title={`${plural(run.refused.length, "folder")} could not be queued`}
          action={
            <Button size="sm" variant="ghost" onClick={run.dismissRefused}>
              Dismiss
            </Button>
          }
        >
          <ul className="mt-1 space-y-0.5">
            {run.refused.map((folder) => (
              <li key={folder.path} className="text-sm">
                <span className="font-mono text-xs">{folder.path}</span> — {folder.error}
              </li>
            ))}
          </ul>
        </Callout>
      )}
      {onAServer && (
        <p className="text-sm text-muted">
          This copy runs on the server and cannot open a folder on your PC. Choose the sessions
          folder (or a ZIP) below to upload it.
        </p>
      )}
      {run.tooMany && <Callout tone="warn" compact title={run.tooMany} />}
      <div className="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <div className="flex min-w-0 flex-col gap-3">
          <div className={cx(onAServer && "hidden")}>
            {/* One path a line (D264): a delivery day is ten or twelve folders, and this box took
                one. It grows with what is in it, to eight lines, then scrolls. Enter asks, as it
                did when this was a single line; Shift+Enter starts the next folder, and a list
                pasted in keeps its lines. */}
            <Field
              label={several ? `Folders · ${run.folders.length}` : "Folder"}
              hint="Several folders: one on each line. Your files are copied, never moved"
            >
              <textarea
                className={cx(
                  inputClass.replace("h-[30px]", "h-auto min-h-[30px]"),
                  "resize-none py-1 font-mono text-sm leading-snug",
                )}
                rows={Math.min(8, Math.max(1, run.path.split("\n").length))}
                wrap="off"
                value={run.path}
                placeholder="D:\Deliveries\December"
                spellCheck={false}
                autoComplete="off"
                onChange={(event) => run.setPath(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key !== "Enter" || event.shiftKey) return;
                  event.preventDefault();
                  if (ready && !run.reading) run.prescan.mutate(run.path);
                }}
              />
            </Field>
          </div>
          <div>
            <Field label="Note (optional)">
              <input
                className={inputClass}
                value={run.note}
                maxLength={500}
                placeholder="Who it is from, or what it is"
                onChange={(event) => run.setNote(event.target.value)}
              />
            </Field>
          </div>
          <div className={cx("flex flex-wrap items-center gap-2", onAServer && "hidden")}>
            <Button
              variant="primary"
              loading={run.reading}
              disabled={!ready}
              onClick={() => run.prescan.mutate(run.path)}
              className="w-full sm:w-auto"
            >
              <Icon.Scan size={12} {...ICON} />
              {several ? `Pre-scan ${run.folders.length} folders` : "Pre-scan"}
            </Button>
            <Button
              variant="ghost"
              disabled={!ready}
              loading={several ? run.startMany.isPending : run.start.isPending}
              onClick={() => (several ? run.startMany.mutate(run.folders) : run.start.mutate())}
              className="w-full sm:w-auto"
              title={
                several
                  ? "Each folder is its own import, taken one after another in this order"
                  : "The same checks run either way; the pre-scan shows them first"
              }
            >
              <Icon.Imports size={12} {...ICON} />
              {several ? `Import ${run.folders.length} folders now` : "Import without pre-scan"}
            </Button>
          </div>
        </div>

        <div
          className={cx(
            "flex flex-col justify-center rounded-panel border border-dashed px-4 py-5 transition-colors",
            dragging ? "border-accent bg-accent-soft" : "border-line bg-sunken",
          )}
          onDragEnter={(event) => {
            event.preventDefault();
            setDragging(true);
          }}
          onDragOver={(event) => event.preventDefault()}
          onDragLeave={() => setDragging(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragging(false);
            const dt = event.dataTransfer;
            setReadingDrop(true);
            void readDroppedEntries(dt)
              .then((entries) => {
                setReadingDrop(false);
                uploadEntries(entries);
              })
              .catch(() => setReadingDrop(false));
          }}
        >
          <input
            ref={zipInput}
            type="file"
            multiple
            accept=".zip,.session,.json"
            className="hidden"
            onChange={(event) => {
              uploadEntries(entriesFromFileList(event.target.files ?? []));
              event.currentTarget.value = "";
            }}
          />
          <input
            ref={folderInput}
            type="file"
            multiple
            accept=".session,.json"
            className="hidden"
            {...({ webkitdirectory: "", directory: "" } as Record<string, string>)}
            onChange={(event) => {
              uploadEntries(entriesFromFileList(event.target.files ?? []));
              event.currentTarget.value = "";
            }}
          />
          <div className="flex flex-col items-center gap-2 text-center">
            <Icon.Upload size={20} {...ICON} className="text-accent" />
            <p className="text-sm font-medium text-ink">Drop a ZIP or an account folder here</p>
            <div className="flex flex-wrap items-center justify-center gap-2">
              <Button size="sm" onClick={() => zipInput.current?.click()} disabled={run.uploadDelivery.isPending || readingDrop}>
                Choose ZIP or files
              </Button>
              <Button size="sm" onClick={() => folderInput.current?.click()} disabled={run.uploadDelivery.isPending || readingDrop}>
                Choose folder
              </Button>
            </div>
          </div>
          {readingDrop && (
            <p className="mt-2 text-xs text-accent">Reading dropped folder…</p>
          )}
          {run.uploadDelivery.isPending && (
            <div className="mt-2 space-y-1">
              <p className="text-xs text-accent">
                Uploading and checking the delivery…
                {run.uploadProgress && run.uploadProgress.totalBytes > 0 && (
                  <span className="ml-1.5 font-mono text-ink">
                    {bytes(run.uploadProgress.sentBytes)} / {bytes(run.uploadProgress.totalBytes)}
                    {run.uploadProgress.totalFiles > 1
                      ? ` (${run.uploadProgress.doneFiles.toLocaleString()} / ${run.uploadProgress.totalFiles.toLocaleString()} files)`
                      : ""}
                  </span>
                )}
              </p>
              {run.uploadProgress && run.uploadProgress.totalBytes > 0 && (
                <Progress value={run.uploadProgress.sentBytes} max={run.uploadProgress.totalBytes} />
              )}
            </div>
          )}
        </div>
      </div>

      {/* The deliveries' own neighbours, newest first: picked, not typed (§237). One press pre-scans:
          choosing a folder *is* asking what it holds. A folder already taken in says which batch it
          became rather than being hidden, because re-importing after files were added is the normal
          way to work (B1). Not on the server copy, where paths belong to the container. */}
      {!onAServer && recent.length > 0 && (
        <div className="flex flex-col gap-1.5 border-t border-line pt-3">
          <p className="text-xs font-medium text-muted">Recent folders</p>
          <div className="flex flex-wrap gap-2">
            {(allRecent ? recent : recent.slice(0, RECENT_SHOWN)).map((folder) => (
              <button
                key={folder.path}
                type="button"
                disabled={run.reading}
                title={`Pre-scan ${folder.path}`}
                onClick={() => {
                  run.setPath(folder.path);
                  run.prescan.mutate(folder.path);
                }}
                className="press min-w-0 max-w-[260px] rounded-control border border-line bg-sunken px-2.5 py-1.5 text-left hover:border-line-strong disabled:opacity-50"
              >
                <span className="flex min-w-0 items-baseline gap-2">
                  <span className="truncate text-sm font-medium text-ink">{folder.name}</span>
                  {folder.imported_as && (
                    <span className="shrink-0 font-mono text-xs text-good">{batchId(folder.imported_as)}</span>
                  )}
                </span>
                <span className="block truncate text-xs text-muted">
                  {folder.pairs > 0 ? `${plural(folder.pairs, "account")} · ` : ""}
                  {dayLabel(folder.modified_at)}
                </span>
              </button>
            ))}
            {recent.length > RECENT_SHOWN && (
              <Button size="sm" variant="ghost" className="self-center" onClick={() => setAllRecent(!allRecent)}>
                {allRecent ? "Fewer" : `${recent.length - RECENT_SHOWN} more`}
              </Button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

/** The batch that settled last, over the folder box: what it came to, and the way to it. */
function FinishedCard({ run, onOpenAccounts }: { run: Run; onOpenAccounts: OpenAccounts }) {
  const id = run.finished as number;
  const scan = run.finishedScan.data;
  // A verdict that comes in while the page is open arrives; the last one, found on opening, is
  // simply there (§254).
  const arrived = useArrivals([String(id)]);
  const verdict = verdictOf(run.finishedReport.data ?? null, scan);
  return (
    <BatchCard
      className={cx(arrived(String(id)) && "rise")}
      icon={verdict.icon}
      tone={verdict.tone}
      title={
        <>
          <span className="font-mono">{batchId(id)}</span> · {verdict.title}
        </>
      }
      body={verdict.body}
      parts={whereTheyAre(scan)}
      onOpen={(part) => onOpenAccounts(id, part)}
      actions={
        <>
          <Button size="sm" variant="ghost" onClick={() => run.showReport(id)}>
            <Icon.History size={11} {...ICON} />
            Report
          </Button>
          {(scan?.total ?? 0) > 0 && (
            <Button size="sm" variant="ghost" onClick={() => onOpenAccounts(id)}>
              <Icon.Inventory size={11} {...ICON} />
              Open in Inventory
            </Button>
          )}
          <Tooltip tip="Dismiss. The batch stays in the history below">
            <button
              type="button"
              aria-label="Dismiss"
              onClick={run.dismissFinished}
              className="press rounded p-1 text-faint hover:bg-surface hover:text-ink"
            >
              <Icon.Close size={13} {...ICON} />
            </button>
          </Tooltip>
        </>
      }
    />
  );
}

/* ---------------------------------------------------------------- 2 · pre-scan */

/** One folder being read. It says how far it is — the pairs are counted as they are read —
 *  and it can be stopped: nothing has been written, so stopping costs nothing. It was a
 *  spinner over five grey bars for as long as the folder was large (D264). */
function PrescanStep({ run }: { run: Run }) {
  const row = run.scanRows[0];
  const counted = row !== undefined && (row.total ?? 0) > 0;
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="flex min-w-0 items-center gap-2 text-base font-semibold text-ink">
          <Icon.Spinner size={13} {...ICON} className="shrink-0 animate-spin text-accent" />
          {prescanSaid(row)}
        </span>
        <span className="min-w-0 truncate font-mono text-sm text-muted">{row?.input ?? run.path}</span>
        <span className="ml-auto">
          <Button size="sm" onClick={run.stopPrescan}>
            <Icon.Stop size={11} {...ICON} />
            Stop
          </Button>
        </span>
      </div>
      <Progress value={row?.done ?? 0} max={counted ? (row?.total ?? 1) : 1} />
      <p className="text-sm text-muted">
        {row?.stage === "exits"
          ? "Every pair is read — dialling the exits they name. Nothing is copied"
          : "Checking every pair — nothing is copied"}
      </p>
      {!counted && (
        <div className="space-y-1.5">
          {[0, 1, 2].map((line) => (
            <div key={line} className="shimmer h-[22px] rounded-control" style={{ animationDelay: `${line * 90}ms` }} />
          ))}
        </div>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ 4 · import */

function ImportingStep({ run }: { run: Run }) {
  const progress = run.progress;
  // Pairs finished since the step was opened slide in; the ones already listed do not (§254).
  const arrived = useArrivals(run.seen.map((row) => String(row.seq)));
  // One button through the whole run, with the same words on the health step: the copy stops
  // at the next pair, what was copied stays, and nothing is dialled behind the operator's back.
  const stop = (
    <Button size="sm" loading={run.cancel.isPending} onClick={() => run.cancel.mutate()}>
      <Icon.Stop size={11} {...ICON} />
      Stop importing
    </Button>
  );

  if (run.taskBroken) {
    const cancelled = run.task.data?.last_error === "cancelled by operator";
    // The task row keeps the last progress snapshot the worker wrote — unthrottled, once the
    // importer has stopped — so this is how far it got. No snapshot means the task was still
    // queued: the folder was never opened.
    const stoppedAt = cancelled && progress ? `Stopped after ${progress.processed} of ${progress.total} pairs` : null;
    // What a stopped copy took in sits unverified — the worker schedules no scan behind a
    // stop — so the way to ask is offered here, by the run's own id.
    const copied = cancelled && progress?.import_id && progress.imported > 0 ? progress.import_id : null;
    return (
      <Callout
        tone={cancelled ? "neutral" : "bad"}
        title={cancelled ? (stoppedAt ?? "Stopped before the worker started it") : "This import failed"}
        action={
          <div className="flex items-center gap-1.5">
            <Button size="sm" variant="ghost" onClick={run.reset}>
              Start over
            </Button>
            {copied !== null ? (
              <Button size="sm" loading={run.rescan.isPending} onClick={() => run.scanCopied(copied)}>
                <Icon.Verify size={11} {...ICON} />
                Scan what was copied
              </Button>
            ) : (
              <Button size="sm" loading={run.retry.isPending} onClick={() => run.retry.mutate()}>
                <Icon.Refresh size={11} {...ICON} />
                Retry
              </Button>
            )}
          </div>
        }
      >
        {cancelled
          ? stoppedAt
            ? `What was copied stays, unverified${copied !== null ? " — scan it when you are ready" : ""}; the folder is untouched`
            : "Nothing was copied; the folder is untouched"
          : run.task.data?.last_error
            ? shortReason(run.task.data.last_error)
            : "The worker gave up — Retry skips what was already copied"}
      </Callout>
    );
  }

  if (run.waitingForVault) {
    return (
      <Callout tone="warn" title="Waiting for the vault to be unlocked" action={stop}>
        Unlock the vault and it starts on its own
      </Callout>
    );
  }

  if (run.queuedBehindWork) {
    return (
      <Callout tone="info" title="Queued" action={stop} icon={<Icon.Pending size={13} {...ICON} />}>
        {run.aheadInQueue > 0
          ? `Behind ${plural(run.aheadInQueue, "other folder")}; it starts on its own`
          : "It starts on its own"}
      </Callout>
    );
  }

  if (run.stalledNoWorker) {
    return (
      <Callout tone="warn" title="Queued, but nothing is running it" action={stop}>
        The worker is not running — restart the app, or stop
      </Callout>
    );
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="flex items-center gap-2 text-base font-semibold text-ink">
          <Icon.Spinner size={13} {...ICON} className="animate-spin text-accent" />
          {progress ? (
            <>
              Importing {progress.processed} of {progress.total}
              <span className="font-mono font-normal tabular-nums text-muted">
                {progress.percentage}%
              </span>
            </>
          ) : (
            "Reading the folder"
          )}
        </span>
        <span className="ml-auto">{stop}</span>
      </div>

      <Progress value={progress?.processed ?? 0} max={progress?.total ?? 1} />

      {progress ? (
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
          {/* Plain words. "duplicate" and "quarantined" are what the database calls these; the
              operator calls them "already held" and "broken", and the rest of this page does too. */}
          <Outcome label="taken in" value={progress.imported} tone="good" />
          <Outcome label="already held" value={progress.duplicate} tone="neutral" />
          {/* "broken", not "dead": while the folder is being read, Telegram has not been asked
              about anything yet. Accounts *Telegram* refuses are found by the health scan next. */}
          <Outcome label="broken" value={progress.quarantined} tone="warn" />
          <Outcome label="failed" value={progress.failed} tone="bad" />
        </div>
      ) : (
        <p className="text-sm text-muted">The source folder is not modified</p>
      )}

      {run.seen.length > 0 && (
        <div className="rounded-control border border-line">
          <div className="flex items-baseline justify-between gap-2 border-b border-line px-2.5 py-1.5">
            <span className="text-xs font-medium text-muted">
              Pairs reported finished
            </span>
            {/* The worker publishes the last pair it handled at most once every 0.8 s, so a fast
                folder finishes pairs between two of them. Saying so costs a line and stops this
                being read as a complete log. */}
            <span className="text-xs text-faint">newest first · sampled, not every pair</span>
          </div>
          <ul className="console-scroll max-h-[168px] divide-y divide-line">
            {run.seen.map((row) => (
              <li key={row.seq} className={cx(arrived(String(row.seq)) && "rise", "flex items-center gap-2 px-2.5 py-1")}>
                <span className="w-[38px] shrink-0 text-right font-mono text-xs text-faint">
                  {row.seq}
                </span>
                <span className="font-mono text-xs text-ink">{row.phone}</span>
                {row.outcome && (
                  <span className="ml-auto">
                    <Pill
                      size="sm"
                      kind="plain"
                      value={OUTCOME_LABEL[row.outcome] ?? row.outcome}
                      tone={OUTCOME_TONE[row.outcome] ?? "neutral"}
                    />
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/* --------------------------------------------------------- 5 · health, and done */

function AfterStep({ run, onOpenAccounts }: { run: Run; onOpenAccounts: OpenAccounts }) {
  const report = run.runReport;
  const scan = run.scan.data;
  const importId = run.importId;
  const finished = run.stage === "done";
  const arrived = useArrivals(finished ? ["done"] : []);
  const verdict = verdictOf(report, scan);

  return (
    <div className="flex flex-col gap-3">
      {finished ? (
        <BatchCard
          className={cx(arrived("done") && "rise")}
          icon={verdict.icon}
          tone={verdict.tone}
          title={verdict.title}
          body={verdict.body}
          parts={whereTheyAre(scan)}
          onOpen={importId === null ? undefined : (part) => onOpenAccounts(importId, part)}
        />
      ) : (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <span className="flex items-center gap-2 text-base font-semibold text-ink">
            <Icon.Spinner size={13} {...ICON} className="animate-spin text-accent" />
            Checking that every account signs in
          </span>
          <span className="text-sm text-muted">The files are copied. You can leave this page</span>
          {/* The same button as the import step, over the second half of the run: every dial not
              yet started is withdrawn, one in flight finishes, nothing copied is undone. */}
          <span className="ml-auto">
            <Button size="sm" loading={run.stop.isPending} onClick={() => run.stop.mutate()}>
              <Icon.Stop size={11} {...ICON} />
              Stop importing
            </Button>
          </span>
        </div>
      )}

      {report && (report.duplicates_skipped > 0 || report.orphans_resolved > 0) && (
        <p className="text-sm text-muted">
          {[
            report.duplicates_skipped > 0 && `${report.duplicates_skipped.toLocaleString("en-US")} already held, skipped`,
            report.orphans_resolved > 0 && `${plural(report.orphans_resolved, "waiting half-pair")} completed`,
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
      )}
      {report && !report.reconciles && (
        <Callout tone="bad" compact>
          Counts do not reconcile: a bug to report
        </Callout>
      )}
      {run.runReportError !== null && report === null && (
        <Callout tone="warn" compact>
          The import finished, but its report could not be read: {problemDetail(run.runReportError)}
        </Callout>
      )}

      {importId !== null && (
        <HealthScan
          scan={scan}
          error={run.scan.error}
          onRetry={() => run.scan.refetch()}
          fallbackTotal={report?.imported ?? 0}
          onRescan={() => run.rescan.mutate(importId)}
          rescanPending={run.rescan.isPending}
          onOpenPart={(part) => onOpenAccounts(importId, part)}
        />
      )}

      <div className="flex flex-wrap items-center justify-end gap-2 border-t border-line pt-3">
        {importId !== null && (
          <Button variant="ghost" onClick={() => run.showReport(importId)}>
            <Icon.History size={12} {...ICON} />
            Report
          </Button>
        )}
        {importId !== null && (scan?.total ?? 0) > 0 && (
          <Button onClick={() => onOpenAccounts(importId)}>
            <Icon.Inventory size={12} {...ICON} />
            Open in Inventory
          </Button>
        )}
        <Button variant="primary" onClick={run.reset}>
          <Icon.Reset size={12} {...ICON} />
          Import another folder
        </Button>
      </div>
    </div>
  );
}
