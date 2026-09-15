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

import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import {
  Button,
  Callout,
  Field,
  Pill,
  Progress,
  cx,
  inputClass,
  plural,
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
            <span
              aria-current={mark === "active" ? "step" : undefined}
              title={
                mark === "skipped"
                  ? `${label} was skipped — this import was started without a pre-scan`
                  : undefined
              }
              className={cx(
                "flex h-[26px] items-center gap-1.5 rounded-full border py-0 pl-1 pr-2.5 text-[11.5px] font-medium transition-colors",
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
                  "flex h-[18px] w-[18px] items-center justify-center rounded-full font-mono text-[9.5px] font-bold",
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
}: {
  run: Run;
  onOpenAccounts: (importId: number) => void;
  onOpenRefused: () => void;
  /** Inventory's 2FA Waiting tab — where a number the scan found a cloud password on now is. */
  onOpenTwofaWaiting: () => void;
}) {
  const { stage } = run;
  return (
    <>
      <StepRail stage={stage} prescanned={run.prescanned} />
      <div className="p-3">
        {stage === "source" && <SourceStep run={run} />}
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

function SourceStep({ run }: { run: Run }) {
  const ready = run.path.trim().length > 0;

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-end gap-2.5">
        <div className="min-w-[300px] flex-1">
          <Field label="Folder" hint="A folder of .session and .json pairs, e.g. D:\Deliveries\Batch08">
            <input
              className={cx(inputClass, "font-mono text-[12px]")}
              value={run.path}
              placeholder="D:\…"
              spellCheck={false}
              autoComplete="off"
              aria-label="Folder to import from"
              onChange={(event) => run.setPath(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && ready && !run.prescan.isPending) {
                  run.prescan.mutate(run.path);
                }
              }}
            />
          </Field>
        </div>
        <Button
          variant="primary"
          loading={run.prescan.isPending}
          disabled={!ready}
          onClick={() => run.prescan.mutate(run.path)}
        >
          <Icon.Scan size={12} {...ICON} />
          Pre-scan folder
        </Button>
        <Button
          disabled={!ready}
          loading={run.start.isPending}
          onClick={() => run.start.mutate()}
          title="You can import without pre-scanning; the same checks run either way. The pre-scan only lets you see them first."
        >
          <Icon.Imports size={12} {...ICON} />
          Import without pre-scan
        </Button>
      </div>

    </div>
  );
}

/* ---------------------------------------------------------------- 2 · pre-scan */

function PrescanStep({ path }: { path: string }) {
  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center gap-2 text-[12.5px] font-semibold text-ink">
        <Icon.Spinner size={13} {...ICON} className="animate-spin text-accent" />
        Reading <span className="truncate font-mono text-[11.5px] font-normal text-muted">{path}</span>
      </div>
      <p className="text-[11.5px] text-muted">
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
  const cancel = (
    <Button size="sm" variant="ghost" loading={run.cancel.isPending} onClick={() => run.cancel.mutate()}>
      <Icon.Fail size={11} {...ICON} />
      Cancel
    </Button>
  );

  if (run.taskBroken) {
    const cancelled = run.task.data?.last_error === "cancelled by operator";
    return (
      <Callout
        tone={cancelled ? "neutral" : "bad"}
        title={cancelled ? "Cancelled before the worker started it" : "This import failed"}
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
          ? "Nothing was copied. The folder is untouched and can be imported again at any time."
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
        <span className="flex items-center gap-2 text-[12.5px] font-semibold text-ink">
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
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11.5px]">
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
        <p className="text-[11.5px] text-muted">
          One pair at a time, each on its own transaction — duplicates skipped, broken artefacts
          quarantined, and nothing in the source folder modified.
        </p>
      )}

      {run.seen.length > 0 && (
        <div className="rounded-[7px] border border-line">
          <div className="flex items-baseline justify-between gap-2 border-b border-line px-2.5 py-1.5">
            <span className="text-[11px] font-semibold uppercase tracking-[0.05em] text-faint">
              Pairs reported finished
            </span>
            {/* The worker publishes the last pair it handled at most once every 0.8 s, so a fast
                folder finishes pairs between two of them. Saying so costs a line and stops this
                being read as a complete log. */}
            <span className="text-[10.5px] text-faint">newest first · sampled, not every pair</span>
          </div>
          <ul className="console-scroll max-h-[168px] divide-y divide-line">
            {run.seen.map((row) => (
              <li key={row.seq} className="rise flex items-center gap-2 px-2.5 py-1">
                <span className="w-[38px] shrink-0 text-right font-mono text-[10.5px] text-faint">
                  {row.seq}
                </span>
                <span className="font-mono text-[11px] text-ink">{row.phone}</span>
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
}: {
  run: Run;
  onOpenAccounts: (importId: number) => void;
  onOpenRefused: () => void;
  onOpenTwofaWaiting: () => void;
}) {
  const report = run.runReport;
  const scan = run.scan.data;
  const importId = run.importId;
  const finished = run.stage === "done";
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
        <div className={cx("rise flex items-start gap-3 rounded-[8px] border px-3 py-2.5", tone)}>
          <span className="mt-px shrink-0">{verdict.icon}</span>
          <div className="min-w-0 flex-1">
            <p className="text-[13px] font-semibold">{verdict.title}</p>
            <p className="mt-0.5 text-[11.5px] leading-relaxed opacity-90">{verdict.body}</p>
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
          sub="in quarantine with the verdict"
        />
      </div>

      {report && report.duplicates_skipped > 0 && (
        <p className="text-[11.5px] text-muted">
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
