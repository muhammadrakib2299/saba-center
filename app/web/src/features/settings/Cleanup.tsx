/**
 * The clean-up of sold accounts — what the weekly job removed, and the way back.
 *
 * Seven days after a sale's payment is confirmed, the account's working files are removed
 * from this machine; everything worth keeping about it stays in a permanent archive. The job
 * has run once a week since 2026-10-11 and nothing on any screen said what it did (5c-3): the
 * runs, the decision for each account, the archive of one number and the restore were five
 * routes with no caller. An operator whose disk filled up, or who needed a sold account's
 * files back, had the API and nothing else.
 *
 * Three things, in the order they are needed:
 *
 * * **What it did.** Each run, newest first; a run opens to its decisions, account by account,
 *   in words — *cleaned*, *would be cleaned*, *skipped* and why.
 * * **What it would do.** *Preview* runs it without removing anything. *Run now* is the real
 *   one, behind a confirmation; the server also asks this device for its delete permission.
 * * **One number, back.** Look a number up in the archive and put its files back on disk.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError, api } from "../../api/client";
import type { CleanupRun } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  ConfirmDialog,
  ErrorState,
  Loading,
  Panel,
  Pill,
  RelativeTime,
  Row,
  cx,
  inputClass,
  money,
  plural,
  problemOf,
} from "../../components/ui";
import { useCan } from "../account/session";
import { maskNumber } from "../inventory/chat";
import { CLEANUP_DECISION, megabytes, runWords } from "./cleanupWords";

export function CleanupPanel() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const { can } = useCan();
  const mayRun = can("settings.manage");
  const [openJob, setOpenJob] = useState<number | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [preview, setPreview] = useState<CleanupRun | null>(null);

  const jobs = useQuery({ queryKey: ["cleanup-jobs"], queryFn: () => api.cleanupJobs(20) });

  const run = useMutation({
    mutationFn: (dryRun: boolean) => api.runCleanup({ dry_run: dryRun }),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: ["cleanup-jobs"] });
      if (result.dry_run) {
        setPreview(result);
      } else {
        setPreview(null);
        toast.success("Clean-up finished", `${runWords(result)} · ${megabytes(result.reclaimed_bytes)} freed`);
      }
    },
    onError: (error) => toast.error("The clean-up did not run", problemOf(error)?.detail),
  });

  return (
    <Panel
      title="Clean-up of sold accounts"
      icon={<Icon.Trash size={13} {...ICON} />}
      hint="Seven days after a sale's payment is confirmed, the account's working files are removed. Its archive is kept for ever"
      actions={
        mayRun && (
          <span className="flex gap-1.5">
            <Button
              size="sm"
              loading={run.isPending && run.variables === true}
              onClick={() => run.mutate(true)}
              title="Runs it without removing anything, and says what it would do"
            >
              Preview
            </Button>
            <Button
              size="sm"
              variant="ghost"
              loading={run.isPending && run.variables === false}
              onClick={() => setConfirming(true)}
            >
              Run now
            </Button>
          </span>
        )
      }
    >
      {preview && (
        <p className="mb-2 rounded-control bg-accent-soft px-3 py-2 text-sm text-accent">
          A run now: {runWords(preview)}. Nothing was removed.
        </p>
      )}

      {jobs.isLoading ? (
        <Loading label="Reading the runs" pad={3} />
      ) : jobs.error ? (
        <ErrorState error={jobs.error} onRetry={() => jobs.refetch()} />
      ) : (jobs.data ?? []).length === 0 ? (
        <p className="text-sm text-muted">It has not run yet. It runs by itself once a week.</p>
      ) : (
        <ul className="flex flex-col divide-y divide-line">
          {(jobs.data ?? []).map((job) => (
            <li key={job.id} className="py-2 first:pt-0 last:pb-0">
              <button
                type="button"
                className="flex w-full items-baseline gap-2 text-left"
                aria-expanded={openJob === job.id}
                onClick={() => setOpenJob(openJob === job.id ? null : job.id)}
              >
                <Icon.ChevronRight
                  size={12}
                  {...ICON}
                  className={cx("shrink-0 self-center text-faint", openJob === job.id && "rotate-90")}
                />
                <span className="w-[84px] shrink-0 text-xs text-faint">
                  <RelativeTime value={job.started_at} />
                </span>
                <Pill kind="plain" size="sm" value={job.dry_run ? "preview" : "run"} tone={job.dry_run ? "neutral" : "accent"} />
                <span className="min-w-0 flex-1 text-sm text-ink">{runWords(job)}</span>
                {!job.dry_run && <span className="shrink-0 text-xs text-muted">{megabytes(job.reclaimed_bytes)} freed</span>}
              </button>
              {job.error_summary && <p className="ml-5 mt-0.5 break-words text-xs text-bad">{job.error_summary}</p>}
              {openJob === job.id && <CleanupDecisions jobId={job.id} />}
            </li>
          ))}
        </ul>
      )}

      <ArchiveLookup mayRestore={mayRun} />

      {confirming && (
        <ConfirmDialog
          title="Clean up sold accounts now?"
          tone="danger"
          icon={<Icon.Trash size={16} {...ICON} />}
          body={
            <>
              Removes the working files of every account whose sale was paid for more than seven
              days ago. Each one is archived first, and an account whose archive is not complete
              is left alone.
              <span className="mt-2 block text-muted">Preview first to see which accounts it would take.</span>
            </>
          }
          confirmLabel="Clean up"
          cancelLabel="Not now"
          onConfirm={() => {
            setConfirming(false);
            run.mutate(false);
          }}
          onCancel={() => setConfirming(false)}
        />
      )}
    </Panel>
  );
}

function CleanupDecisions({ jobId }: { jobId: number }) {
  const logs = useQuery({ queryKey: ["cleanup-logs", jobId], queryFn: () => api.cleanupLogs(jobId) });
  if (logs.isLoading) return <Loading label="Reading its decisions" pad={2} />;
  if (logs.error) return <p className="ml-5 mt-1 text-xs text-bad">{problemOf(logs.error)?.detail ?? "Could not read its decisions."}</p>;
  const rows = logs.data ?? [];
  if (rows.length === 0) return <p className="ml-5 mt-1 text-xs text-muted">No account was looked at in this run.</p>;
  return (
    <ul className="scroll-area ml-5 mt-1.5 flex max-h-[220px] flex-col gap-1 rounded-control bg-sunken p-2">
      {rows.map((row) => (
        <li key={row.id} className="flex items-baseline gap-2 text-xs">
          <span className="w-[112px] shrink-0 font-mono text-ink">{maskNumber(row.phone)}</span>
          <span className={cx("shrink-0", row.decision.startsWith("failed") ? "text-bad" : "text-ink")}>
            {CLEANUP_DECISION[row.decision] ?? row.decision.replace(/_/g, " ")}
          </span>
          <span className="min-w-0 flex-1 truncate text-muted">{row.reason}</span>
          {row.files_removed.length > 0 && (
            <span className="shrink-0 text-faint">{plural(row.files_removed.length, "file")}</span>
          )}
        </li>
      ))}
    </ul>
  );
}

/** One number in the permanent archive, and its files put back. */
function ArchiveLookup({ mayRestore }: { mayRestore: boolean }) {
  const toast = useToast();
  const [typed, setTyped] = useState("");
  const [phone, setPhone] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);

  const archive = useQuery({
    queryKey: ["account-archive", phone],
    queryFn: async () => {
      try {
        return await api.accountArchive(phone as string);
      } catch (error) {
        // "Not in the archive" is an answer to a look-up, not a failure of it.
        if (error instanceof ApiError && error.problem.status === 404) return null;
        throw error;
      }
    },
    enabled: phone !== null,
  });

  const restore = useMutation({
    mutationFn: () => api.restoreArchive(phone as string),
    onSuccess: () => {
      toast.success("Files put back", "The account's folder is on disk again.");
      archive.refetch();
    },
    onError: (error) => toast.error("Could not put the files back", problemOf(error)?.detail),
  });

  const digits = typed.replace(/\D/g, "");
  const found = archive.data;
  const size = (found?.files ?? []).reduce((total, file) => total + file.file_size_bytes, 0);

  return (
    <section className="mt-3 border-t border-line pt-3">
      <h3 className="text-sm font-medium text-ink">Find a number in the archive</h3>
      <form
        className="mt-1.5 flex gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          if (digits) setPhone(digits);
        }}
      >
        <input
          className={cx(inputClass, "max-w-[240px] font-mono")}
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
          placeholder="The whole number, digits only"
          inputMode="numeric"
          aria-label="Number to look up in the archive"
        />
        <Button size="sm" type="submit" disabled={!digits} loading={archive.isFetching}>
          Look up
        </Button>
      </form>

      {phone !== null && !archive.isFetching && archive.error && (
        <p className="mt-2 text-xs text-bad">{problemOf(archive.error)?.detail ?? "Could not read the archive."}</p>
      )}
      {phone !== null && !archive.isFetching && !archive.error && found === null && (
        <p className="mt-2 text-sm text-muted">
          {maskNumber(phone)} is not in the archive. A number is archived when it is sold.
        </p>
      )}
      {found && (
        <div className="mt-2">
          <Row label="Number">{maskNumber(found.phone)}</Row>
          <Row label="Sold to">{found.buyer_name ?? "not sold"}</Row>
          <Row label="Sold">{found.sold_at ? <RelativeTime value={found.sold_at} /> : "–"}</Row>
          <Row label="Counts as">
            {found.net_proceeds_cents === null ? "–" : money(found.net_proceeds_cents)}
          </Row>
          <Row label="Payment confirmed">
            {found.payment_verified_at ? <RelativeTime value={found.payment_verified_at} /> : "not yet"}
          </Row>
          <Row label="Working files">
            {found.folder_cleaned_at ? (
              <>
                removed <RelativeTime value={found.folder_cleaned_at} />
              </>
            ) : (
              "still on disk"
            )}
          </Row>
          <Row label="Kept in the archive">
            {plural(found.files.length, "file")} · {megabytes(size)}
          </Row>
          {mayRestore && found.files.length > 0 && (
            <div className="mt-2 flex justify-end">
              <Button size="sm" loading={restore.isPending} onClick={() => setConfirming(true)}>
                Put the files back
              </Button>
            </div>
          )}
        </div>
      )}

      {confirming && found && (
        <ConfirmDialog
          title="Put this account's files back?"
          icon={<Icon.Reset size={16} {...ICON} />}
          body={
            <>
              Writes {plural(found.files.length, "archived file")} for {maskNumber(found.phone)} back
              into the vault. The number was sold: the files are for the record, not for selling
              it again.
            </>
          }
          confirmLabel="Put them back"
          cancelLabel="Leave it"
          onConfirm={() => {
            setConfirming(false);
            restore.mutate();
          }}
          onCancel={() => setConfirming(false)}
        />
      )}
    </section>
  );
}
