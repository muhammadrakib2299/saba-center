/**
 * Take delivery — the whole of it, in one panel that changes what it is showing.
 *
 * Five steps, and every one of them is a fact the backend already publishes rather than a
 * screen the front end invented:
 *
 *   Folder → Pre-scan → Review → Import → Health scan
 *
 * `Pre-scan` and `Review` can be skipped — importing straight from the folder box is allowed,
 * and the same checks run either way — so the rail marks them **skipped**, not done. Claiming
 * a step that did not happen is the same class of lie as a green "Imported 11" over eleven
 * revoked sessions, and this page has been bitten by that once already (**D41**).
 *
 * There is no separate confirm step. An import copies and never moves (**B20**) and duplicates
 * are a normal outcome (**B1**), so there is nothing to be sure about that Review does not
 * already say.
 *
 * **Several folders** (D264). The folder box takes one path a line. One folder walks the rail
 * as it always did; several are pre-scanned into a table (`BatchReview`) and imported as a
 * queue, one import each in the order typed, which the page draws under this panel
 * (`ImportQueue`). The pre-scan says how far it is and can be stopped: it is asked for and
 * then asked about, where it was one request that lasted as long as the folder was large.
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
import { BatchReview } from "./BatchReview";
import { HealthScan } from "./HealthScan";
import { prescanSaid } from "./manyFolders";
import { PreviewReview } from "./PreviewReview";
import type { Stage } from "./useImportRun";
import type { useImportRun } from "./useImportRun";
import {
  OUTCOME_LABEL,
  OUTCOME_TONE,
  Outcome,
  Tile,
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

const STEPS = ["Folder", "Pre-scan", "Review", "Import", "Health scan"] as const;
type Mark = "done" | "active" | "skipped" | "todo";

function railMarks(stage: Stage, prescanned: boolean): Mark[] {
  // Pre-scan and Review were either both done or both skipped; the run cannot half-do them.
  const gate: Mark = prescanned ? "done" : "skipped";
  switch (stage) {
    case "source":
      return ["active", "todo", "todo", "todo", "todo"];
    case "prescan":
      return ["done", "active", "todo", "todo", "todo"];
    case "review":
      return ["done", "done", "active", "todo", "todo"];
    case "importing":
      return ["done", gate, gate, "active", "todo"];
    case "health":
      return ["done", gate, gate, "done", "active"];
    case "done":
      return ["done", gate, gate, "done", "done"];
  }
}

function StepRail({ stage, prescanned }: { stage: Stage; prescanned: boolean }) {
  // The shared stepper: the step in progress is the one `railMarks` calls active; a pre-scan
  // that was skipped reads as passed, which is what it is to the import that followed.
  const at = railMarks(stage, prescanned).indexOf("active");
  return (
    <div className="border-b border-line bg-sunken px-3 py-2">
      <Stepper steps={STEPS.map((label) => ({ label }))} current={at === -1 ? STEPS.length : at} />
    </div>
  );
}

/* ================================================================== the wizard */

export function ImportWizard({
  run,
  onOpenAccounts,
  onOpenRefused,
  onOpenTwofaWaiting,
  onOpenWall,
}: {
  run: Run;
  onOpenAccounts: (importId: number) => void;
  onOpenRefused: () => void;
  /** Inventory's 2FA Waiting tab — where a number the scan found a cloud password on now is. */
  onOpenTwofaWaiting: () => void;
  /** Inventory filtered to the cloud-password-wall sessions (`?twofa_wall=true`). */
  onOpenWall: () => void;
}) {
  const { stage } = run;
  return (
    <>
      <StepRail stage={stage} prescanned={run.prescanned} />
      <div className="p-3">
        {stage === "source" && (
          <SourceStep
            run={run}
            onOpenAccounts={onOpenAccounts}
            onOpenTwofaWaiting={onOpenTwofaWaiting}
          />
        )}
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
        {(stage === "health" || stage === "done") && (
          <AfterStep
            run={run}
            onOpenAccounts={onOpenAccounts}
            onOpenRefused={onOpenRefused}
            onOpenTwofaWaiting={onOpenTwofaWaiting}
            onOpenWall={onOpenWall}
          />
        )}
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

function SourceStep({
  run,
  onOpenAccounts,
  onOpenTwofaWaiting,
}: {
  run: Run;
  onOpenAccounts: (importId: number) => void;
  onOpenTwofaWaiting: () => void;
}) {
  // More folders than one request takes are said here, before any of them is read.
  const ready = run.folders.length > 0 && run.tooMany === null;
  const several = run.folders.length > 1;
  const recent = run.recent.data ?? [];
  // The copy on a server (D125) cannot open a folder on the operator's PC: the path box there
  // could only ever answer "could not be opened" (twice on 2026-11-18). The upload box below
  // is the way in, so on a server it is the only one offered.
  const onAServer = useOnAServer();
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
        <FinishedStrip run={run} onOpenAccounts={onOpenAccounts} onOpenTwofaWaiting={onOpenTwofaWaiting} />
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
      <div className="flex flex-wrap items-end gap-2.5">
        <div className={cx("w-full min-w-0 flex-1 sm:min-w-[280px]", onAServer && "hidden")}>
          {/* One path a line (D264): a delivery day is ten or twelve folders, and this box took
              one. It grows with what is in it, to eight lines, then scrolls. Enter asks, as it
              did when this was a single line; Shift+Enter starts the next folder, and a list
              pasted in keeps its lines. */}
          <Field label={several ? `Folders · ${run.folders.length}` : "Folder"}>
            <textarea
              className={cx(
                inputClass.replace("h-[30px]", "h-auto min-h-[30px]"),
                "resize-none py-1 font-mono text-sm leading-snug",
              )}
              rows={Math.min(8, Math.max(1, run.path.split("\n").length))}
              wrap="off"
              value={run.path}
              placeholder="D:\… (several folders: one a line)"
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
        <div className="w-full min-w-0 flex-1 sm:min-w-[220px]">
          <Field label="Import note">
            <input
              className={inputClass}
              value={run.note}
              maxLength={500}
              placeholder="e.g. Batch 12 from supplier"
              onChange={(event) => run.setNote(event.target.value)}
            />
          </Field>
        </div>
        <Button
          variant="primary"
          loading={run.reading}
          disabled={!ready}
          onClick={() => run.prescan.mutate(run.path)}
          className={cx("w-full sm:w-auto", onAServer && "hidden")}
        >
          <Icon.Scan size={12} {...ICON} />
          {several ? `Pre-scan ${run.folders.length} folders` : "Pre-scan folder"}
        </Button>
        <Button
          disabled={!ready}
          loading={several ? run.startMany.isPending : run.start.isPending}
          onClick={() => (several ? run.startMany.mutate(run.folders) : run.start.mutate())}
          className={cx("w-full sm:w-auto", onAServer && "hidden")}
          title={
            several
              ? "Each folder is its own import, taken one after another in this order"
              : "The same checks run either way; the pre-scan shows them first"
          }
        >
          <Icon.Imports size={12} {...ICON} />
          {several ? `Import ${run.folders.length} folders` : "Import without pre-scan"}
        </Button>
      </div>

      <div
        className={cx(
          "rounded-panel border-2 border-dashed px-3 py-3 transition-colors",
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
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <Icon.File size={15} {...ICON} className="shrink-0 text-accent" />
            <div className="min-w-0">
              <p className="text-sm font-medium text-ink">Drop a ZIP or account folder here</p>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            <Button size="sm" variant="ghost" onClick={() => zipInput.current?.click()} disabled={run.uploadDelivery.isPending || readingDrop}>
              Choose ZIP/files
            </Button>
            <Button size="sm" variant="ghost" onClick={() => folderInput.current?.click()} disabled={run.uploadDelivery.isPending || readingDrop}>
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

      {/* The deliveries' own neighbours, newest first — picked, not typed (§237). Every import
          on the operator's laptop came from the same parent folder, typed by hand each time,
          and a typed path was the one mistake this step still had. One choice pre-scans:
          choosing a folder *is* asking what it holds. A folder already taken in is marked
          rather than hidden, because re-importing after files were added is the normal way
          to work (B1). Hidden on the server copy, where paths belong to the container. */}
      {!onAServer && recent.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-sm text-muted">
          <span>or pick a recent delivery</span>
          <select
            className={cx(inputClass, "h-[30px] w-auto max-w-full py-0 text-sm")}
            value=""
            aria-label="Recent deliveries"
            disabled={run.reading}
            onChange={(event) => {
              const chosen = event.target.value;
              if (!chosen) return;
              run.setPath(chosen);
              run.prescan.mutate(chosen);
            }}
          >
            <option value="">Recent deliveries…</option>
            {recent.map((folder) => (
              <option key={folder.path} value={folder.path}>
                {folder.name} · {dayLabel(folder.modified_at)} · {plural(folder.pairs, "pair")}
                {folder.imported_as ? ` · imported #${folder.imported_as}` : ""}
              </option>
            ))}
          </select>
        </div>
      )}
    </div>
  );
}

/** The run that settled last, over the folder box: its verdict, the four counts, and the
 *  three places to go — where the After step's footer used to be, without occupying the
 *  panel the next delivery starts from. */
function FinishedStrip({
  run,
  onOpenAccounts,
  onOpenTwofaWaiting,
}: {
  run: Run;
  onOpenAccounts: (importId: number) => void;
  onOpenTwofaWaiting: () => void;
}) {
  const id = run.finished as number;
  const report = run.finishedReport.data ?? null;
  const scan = run.finishedScan.data;
  // A verdict that comes in while the page is open arrives; the last one, found on opening, is
  // simply there (§254).
  const arrived = useArrivals([String(id)]);
  const verdict = verdictOf(report, scan);
  const locked = scan?.outcomes?.needs_2fa ?? 0;
  const admitted = scan?.admitted ?? report?.imported ?? 0;
  const tone = {
    good: "border-good-soft bg-good-soft text-good",
    warn: "border-warn-soft bg-warn-soft text-warn",
    bad: "border-bad-soft bg-bad-soft text-bad",
    neutral: "border-line bg-sunken text-muted",
  }[verdict.tone];

  return (
    <div className={cx(arrived(String(id)) && "rise", "flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-panel border px-3 py-2", tone)}>
      <span className="shrink-0">{verdict.icon}</span>
      <div className="min-w-[200px] flex-1">
        <p className="text-base font-semibold">
          Import #{id} · {verdict.title}
        </p>
        <p className="text-sm leading-snug opacity-90">{verdict.body}</p>
      </div>
      <div className="flex flex-wrap items-center gap-x-3 text-sm">
        <Outcome label="admitted" value={admitted} tone="good" />
        <Outcome label="sellable now" value={scan?.sellable ?? 0} tone="accent" />
        {locked > 0 && <Outcome label="cloud password" value={locked} tone="warn" />}
        {(scan?.rejected ?? 0) > 0 && <Outcome label="refused" value={scan?.rejected ?? 0} tone="bad" />}
      </div>
      <div className="flex flex-wrap items-center gap-1">
        <Button size="sm" variant="ghost" onClick={() => run.showReport(id)}>
          <Icon.History size={11} {...ICON} />
          Full report
        </Button>
        {admitted > 0 && (
          <Button size="sm" variant="ghost" onClick={() => onOpenAccounts(id)}>
            <Icon.Inventory size={11} {...ICON} />
            Open these accounts
          </Button>
        )}
        {locked > 0 && (
          <Button size="sm" variant="ghost" onClick={onOpenTwofaWaiting}>
            2FA Waiting
            <Icon.ChevronRight size={11} {...ICON} />
          </Button>
        )}
        <Tooltip tip="Dismiss — the run stays in the history below">
          <button
            type="button"
            aria-label="Dismiss"
            onClick={run.dismissFinished}
            className="press rounded p-0.5 text-faint hover:bg-sunken hover:text-ink"
          >
            <Icon.Fail size={12} {...ICON} />
          </button>
        </Tooltip>
      </div>
    </div>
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

function AfterStep({
  run,
  onOpenAccounts,
  onOpenTwofaWaiting,
  onOpenWall,
}: {
  run: Run;
  onOpenAccounts: (importId: number) => void;
  onOpenRefused: () => void;
  onOpenTwofaWaiting: () => void;
  onOpenWall: () => void;
}) {
  const report = run.runReport;
  const scan = run.scan.data;
  const importId = run.importId;
  const finished = run.stage === "done";
  const arrived = useArrivals(finished ? ["done"] : []);
  const verdict = verdictOf(report, scan);

  const tone = {
    good: "border-good-soft bg-good-soft text-good",
    warn: "border-warn-soft bg-warn-soft text-warn",
    bad: "border-bad-soft bg-bad-soft text-bad",
    neutral: "border-line bg-sunken text-muted",
  }[verdict.tone];

  return (
    <div className="flex flex-col gap-3">
      {finished ? (
        <div className={cx(arrived("done") && "rise", "flex items-start gap-3 rounded-panel border px-3 py-2.5", tone)}>
          <span className="mt-px shrink-0">{verdict.icon}</span>
          <div className="min-w-0 flex-1">
            <p className="text-base font-semibold">{verdict.title}</p>
            <p className="mt-0.5 text-sm">{verdict.body}</p>
          </div>
        </div>
      ) : (
        <Callout
          tone="info"
          compact
          icon={<Icon.Spinner size={13} {...ICON} className="animate-spin" />}
          action={
            // The same button as the import step, over the second half of the run: every dial
            // not yet started is withdrawn, one in flight finishes, nothing copied is undone.
            <Button size="sm" loading={run.stop.isPending} onClick={() => run.stop.mutate()}>
              <Icon.Stop size={11} {...ICON} />
              Stop importing
            </Button>
          }
        >
          Files in — proving every account signs in
        </Callout>
      )}

      <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
        <Tile label="Taken in" value={scan?.total ?? report?.found ?? 0} sub="pairs copied into the vault" />
        <Tile
          label="Admitted"
          value={scan?.admitted ?? report?.imported ?? 0}
          tone={(scan?.admitted ?? report?.imported ?? 0) > 0 ? "good" : "faint"}
          sub="accounts Telegram accepted"
        />
        <Tile
          label="Sellable now"
          value={scan?.sellable ?? 0}
          tone={(scan?.sellable ?? 0) > 0 ? "accent" : "faint"}
          sub="verified and ready to route"
        />
        <Tile
          label="Refused"
          value={scan?.rejected ?? 0}
          tone={(scan?.rejected ?? 0) > 0 ? "warn" : "faint"}
          sub="on Inventory under Dead, with the verdict"
        />
      </div>

      {report && report.duplicates_skipped > 0 && (
        <p className="text-sm text-muted">
          {report.duplicates_skipped} already held, skipped
        </p>
      )}
      {report && report.orphans_resolved > 0 && (
        <Callout tone="good" compact>
          {report.orphans_resolved} waiting half-pair{report.orphans_resolved === 1 ? "" : "s"} completed
        </Callout>
      )}
      {report && !report.reconciles && (
        <Callout tone="bad" compact>
          Counts do not reconcile: a bug to report
        </Callout>
      )}
      {run.runReportError !== null && report === null && (
        <Callout tone="warn" compact>
          The import finished, but its report could not be read —{" "}
          {problemDetail(run.runReportError)}. The health scan below is unaffected; the counts
          above are the scan&rsquo;s.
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
          onOpenAccounts={() => onOpenAccounts(importId)}
          onOpenTwofaWaiting={onOpenTwofaWaiting}
          onOpenWall={onOpenWall}
        />
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3">
        <div className="flex flex-wrap items-center gap-2">
          {importId !== null && (
            <Button variant="ghost" onClick={() => run.showReport(importId)}>
              <Icon.History size={12} {...ICON} />
              Full report
            </Button>
          )}
          {/* Inventory, under *Refused* — one row per number, with its country and the
              verdict. It used to open a tab on this page that listed the two files each
              rejection leaves behind, so every number appeared twice under a filename. */}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="primary" onClick={run.reset}>
            <Icon.Reset size={12} {...ICON} />
            Import another folder
          </Button>
        </div>
      </div>
    </div>
  );
}
