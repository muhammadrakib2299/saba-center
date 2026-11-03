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
import { HealthScan } from "./HealthScan";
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
  const marks = railMarks(stage, prescanned);
  return (
    <ol className="scroll-x flex items-center gap-1.5 border-b border-line bg-sunken px-3 py-2">
      {STEPS.map((label, index) => {
        const mark = marks[index];
        return (
          <li key={label} className="flex shrink-0 items-center gap-1.5">
            <Tooltip tip={
                mark === "skipped"
                  ? `${label} was skipped — this import was started without a pre-scan`
                  : undefined
              }>
              <span
                aria-current={mark === "active" ? "step" : undefined}
                className={cx(
                  "flex h-[26px] items-center gap-1.5 rounded-full border py-0 pl-1 pr-2.5 text-sm font-medium transition-colors",
                  mark === "active"
                    ? "border-accent bg-accent text-accent-ink"
                    : mark === "done"
                      ? "border-good-soft bg-good-soft text-good"
                      : mark === "skipped"
                        ? "border-line bg-surface text-faint"
                        : "border-line bg-surface text-faint",
                )}
              >
                <span
                  className={cx(
                    "flex h-[18px] w-[18px] items-center justify-center rounded-full font-mono text-2xs font-bold",
                    mark === "active"
                      ? "bg-accent-ink text-accent"
                      : mark === "done"
                        ? "bg-good text-good-ink"
                        : "bg-sunken text-faint",
                  )}
                >
                  {mark === "done" ? (
                    <Icon.Check size={11} {...ICON} />
                  ) : mark === "skipped" ? (
                    "–"
                  ) : (
                    index + 1
                  )}
                </span>
                {label}
              </span>
            </Tooltip>
            {index < STEPS.length - 1 && (
              <span
                className={cx(
                  "h-px w-4 rounded transition-colors",
                  marks[index] === "done" ? "bg-good" : "bg-line-strong",
                )}
              />
            )}
          </li>
        );
      })}
    </ol>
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
        {stage === "prescan" && <PrescanStep path={run.path} />}
        {stage === "review" && run.preview && (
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
  const ready = run.path.trim().length > 0;
  const folders = run.folders.data ?? [];
  const [dragging, setDragging] = useState(false);
  const zipInput = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);
  const uploadFiles = (files: File[]) => {
    const accepted = files.filter((file) => /\.(zip|session|json)$/i.test(file.name));
    if (accepted.length > 0) run.uploadDelivery.mutate(accepted);
  };

  return (
    <div className="flex flex-col gap-3">
      {run.finished !== null && (
        <FinishedStrip run={run} onOpenAccounts={onOpenAccounts} onOpenTwofaWaiting={onOpenTwofaWaiting} />
      )}
      <div className="flex flex-wrap items-end gap-2.5">
        <div className="w-full min-w-0 flex-1 sm:min-w-[280px]">
          <Field label="Folder" hint="A folder of .session and .json pairs, e.g. D:\Deliveries\Batch08">
            <input
              className={cx(inputClass, "font-mono text-sm")}
              value={run.path}
              placeholder="D:\…"
              spellCheck={false}
              autoComplete="off"
              onChange={(event) => run.setPath(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && ready && !run.prescan.isPending) {
                  run.prescan.mutate(run.path);
                }
              }}
            />
          </Field>
        </div>
        <div className="w-full min-w-0 flex-1 sm:min-w-[220px]">
          <Field label="Import note" hint="Optional label saved with this delivery">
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
          loading={run.prescan.isPending}
          disabled={!ready}
          onClick={() => run.prescan.mutate(run.path)}
          className="w-full sm:w-auto"
        >
          <Icon.Scan size={12} {...ICON} />
          Pre-scan folder
        </Button>
        <Button
          disabled={!ready}
          loading={run.start.isPending}
          onClick={() => run.start.mutate()}
          className="w-full sm:w-auto"
          title="You can import without pre-scanning; the same checks run either way. The pre-scan only lets you see them first."
        >
          <Icon.Imports size={12} {...ICON} />
          Import without pre-scan
        </Button>
      </div>

      <div
        className={cx(
          "rounded-[8px] border-2 border-dashed px-3 py-3 transition-colors",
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
          uploadFiles(Array.from(event.dataTransfer.files));
        }}
      >
        <input
          ref={zipInput}
          type="file"
          multiple
          accept=".zip,.session,.json"
          className="hidden"
          onChange={(event) => {
            uploadFiles(Array.from(event.target.files ?? []));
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
            uploadFiles(Array.from(event.target.files ?? []));
            event.currentTarget.value = "";
          }}
        />
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <Icon.File size={15} {...ICON} className="shrink-0 text-accent" />
            <div className="min-w-0">
              <p className="text-sm font-medium text-ink">Drop a ZIP or account folder here</p>
              <p className="text-xs text-muted">It will be staged for review — nothing imports until you accept it.</p>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            <Button size="sm" variant="ghost" onClick={() => zipInput.current?.click()} disabled={run.uploadDelivery.isPending}>
              Choose ZIP/files
            </Button>
            <Button size="sm" variant="ghost" onClick={() => folderInput.current?.click()} disabled={run.uploadDelivery.isPending}>
              Choose folder
            </Button>
          </div>
        </div>
        {run.uploadDelivery.isPending && (
          <p className="mt-2 text-xs text-accent">Uploading and checking the delivery…</p>
        )}
      </div>

      {/* The deliveries' own neighbours, newest first — picked, not typed (§237). Every import
          on the operator's laptop came from the same parent folder, typed by hand each time,
          and a typed path was the one mistake this step still had. One choice pre-scans:
          choosing a folder *is* asking what it holds. A folder already taken in is marked
          rather than hidden, because re-importing after files were added is the normal way
          to work (B1). */}
      {folders.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-sm text-muted">
          <span>or pick a recent delivery</span>
          <select
            className={cx(inputClass, "h-[30px] w-auto max-w-full py-0 text-sm")}
            value=""
            aria-label="Recent deliveries"
            disabled={run.prescan.isPending}
            onChange={(event) => {
              const chosen = event.target.value;
              if (!chosen) return;
              run.setPath(chosen);
              run.prescan.mutate(chosen);
            }}
          >
            <option value="">Recent deliveries…</option>
            {folders.map((folder) => (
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
    <div className={cx(arrived(String(id)) && "rise", "flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-[8px] border px-3 py-2", tone)}>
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

function PrescanStep({ path }: { path: string }) {
  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center gap-2 text-base font-semibold text-ink">
        <Icon.Spinner size={13} {...ICON} className="animate-spin text-accent" />
        Reading <span className="truncate font-mono text-sm font-normal text-muted">{path}</span>
      </div>
      <p className="text-sm text-muted">
        Every pair is checked for a matching <span className="font-mono">.json</span>, credentials
        complete enough to build a client from, a readable session, and an exit that still accepts
        ours. Nothing is copied.
      </p>
      <div className="space-y-1.5">
        {[0, 1, 2, 3, 4].map((row) => (
          <div key={row} className="shimmer h-[22px] rounded-[5px]" style={{ animationDelay: `${row * 90}ms` }} />
        ))}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ 4 · import */

function ImportingStep({ run }: { run: Run }) {
  const progress = run.progress;
  // Pairs finished since the step was opened slide in; the ones already listed do not (§254).
  const arrived = useArrivals(run.seen.map((row) => String(row.seq)));
  const cancel = (
    <Button size="sm" variant="ghost" loading={run.cancel.isPending} onClick={() => run.cancel.mutate()}>
      <Icon.Fail size={11} {...ICON} />
      Cancel
    </Button>
  );

  if (run.taskBroken) {
    const cancelled = run.task.data?.last_error === "cancelled by operator";
    // The task row keeps the last progress snapshot the worker wrote — unthrottled, once the
    // importer has stopped — so this is how far it got. No snapshot means the task was still
    // queued: the folder was never opened.
    const stoppedAt = cancelled && progress ? `Stopped after ${progress.processed} of ${progress.total} pairs` : null;
    return (
      <Callout
        tone={cancelled ? "neutral" : "bad"}
        title={cancelled ? (stoppedAt ?? "Stopped before the worker started it") : "This import failed"}
        action={
          <div className="flex items-center gap-1.5">
            <Button size="sm" variant="ghost" onClick={run.reset}>
              Start over
            </Button>
            <Button size="sm" loading={run.retry.isPending} onClick={() => run.retry.mutate()}>
              <Icon.Refresh size={11} {...ICON} />
              Retry
            </Button>
          </div>
        }
      >
        {cancelled
          ? stoppedAt
            ? "What was copied stays — every pair before the stop is in the vault and in inventory; the rest was never read. The folder is untouched and can be imported again at any time."
            : "Nothing was copied. The folder is untouched and can be imported again at any time."
          : run.task.data?.last_error ||
            "The worker gave up on this task. Retrying starts a fresh run over the same folder; anything already copied is skipped as a duplicate."}
      </Callout>
    );
  }

  if (run.waitingForVault) {
    return (
      <Callout tone="warn" title="Waiting for the vault to be unlocked" action={cancel}>
        The vault is locked, so the worker cannot write account secrets and has put this import
        back in the queue. Nothing has been read or copied. Unlock the vault — sign in with the
        vault key — and it starts on its own within a minute.
      </Callout>
    );
  }

  if (run.queuedBehindWork) {
    return (
      <Callout tone="info" title="Queued" action={cancel} icon={<Icon.Pending size={13} {...ICON} />}>
        The worker takes one task at a time and is busy with{" "}
        {run.aheadInQueue > 0 ? `${plural(run.aheadInQueue, "other job")}` : "other work"}. Nothing
        has been read or copied yet; this starts on its own as soon as the queue reaches it.
      </Callout>
    );
  }

  if (run.stalledNoWorker) {
    return (
      <Callout tone="warn" title="Queued, but nothing is running it" action={cancel}>
        The background worker is not running, so this import cannot start. Restart the app and it
        will begin on its own — or cancel it.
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
        <span className="ml-auto">{cancel}</span>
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
        <p className="text-sm text-muted">
          One pair at a time, each on its own transaction — duplicates skipped, broken artefacts
          quarantined, and nothing in the source folder modified.
        </p>
      )}

      {run.seen.length > 0 && (
        <div className="rounded-[7px] border border-line">
          <div className="flex items-baseline justify-between gap-2 border-b border-line px-2.5 py-1.5">
            <span className="text-xs font-semibold uppercase tracking-[0.05em] text-faint">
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
  onOpenRefused,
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
        <div className={cx(arrived("done") && "rise", "flex items-start gap-3 rounded-[8px] border px-3 py-2.5", tone)}>
          <span className="mt-px shrink-0">{verdict.icon}</span>
          <div className="min-w-0 flex-1">
            <p className="text-base font-semibold">{verdict.title}</p>
            <p className="mt-0.5 text-sm leading-relaxed opacity-90">{verdict.body}</p>
          </div>
        </div>
      ) : (
        <Callout tone="info" compact icon={<Icon.Spinner size={13} {...ICON} className="animate-spin" />}>
          The files are in. Every new account is now being dialled to prove it still signs in — this
          is the half that decides what you can actually sell.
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
          {report.duplicates_skipped} number{report.duplicates_skipped === 1 ? " was" : "s were"}{" "}
          already held and skipped — a normal outcome, not an error.
        </p>
      )}
      {report && report.orphans_resolved > 0 && (
        <Callout tone="good" compact>
          {report.orphans_resolved} orphan{report.orphans_resolved === 1 ? "" : "s"} completed by this
          import — a half-pair that had been waiting in quarantine found its other half.
        </Callout>
      )}
      {report && !report.reconciles && (
        <Callout tone="bad" compact>
          Counts do not reconcile. This is a bug — please report it.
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
          {(scan?.rejected ?? 0) > 0 && (
            <Button variant="ghost" onClick={onOpenRefused}>
              <Icon.Alert size={12} {...ICON} />
              See what was refused
            </Button>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {importId !== null && (scan?.admitted ?? 0) > 0 && (
            <Button onClick={() => onOpenAccounts(importId)}>
              <Icon.Inventory size={12} {...ICON} />
              Open these accounts
            </Button>
          )}
          <Button variant="primary" onClick={run.reset}>
            <Icon.Reset size={12} {...ICON} />
            Import another folder
          </Button>
        </div>
      </div>
    </div>
  );
}
