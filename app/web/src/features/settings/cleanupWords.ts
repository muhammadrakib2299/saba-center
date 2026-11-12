/**
 * The clean-up of sold accounts, in words. Pure, so each can be pinned — and so the table of
 * decisions can be read against the ones the server writes.
 */

/** Every decision the clean-up writes for an account, as a person reads it. */
export const CLEANUP_DECISION: Record<string, string> = {
  folder_deleted: "Cleaned",
  dry_run_eligible: "Would be cleaned",
  already_cleaned: "Already cleaned",
  skipped: "Skipped",
  failed_archival: "Kept: the archive could not be written",
  failed_archive_incomplete: "Kept: the archive is not complete",
  failed_deletion: "Kept: a file could not be removed",
  failed_path_security: "Kept: its folder is not inside the vault",
};

export function megabytes(bytes: number): string {
  if (bytes <= 0) return "0 MB";
  const size = bytes / (1024 * 1024);
  return size < 0.1 ? "<0.1 MB" : `${size.toFixed(size < 10 ? 1 : 0)} MB`;
}

/** What one run did, in a sentence: the count that matters first. */
export function runWords(run: {
  dry_run: boolean;
  accounts_scanned: number;
  accounts_eligible: number;
  accounts_cleaned: number;
  accounts_failed: number;
}): string {
  const of = `of ${run.accounts_scanned} sold account${run.accounts_scanned === 1 ? "" : "s"}`;
  const failed = run.accounts_failed > 0 ? ` · ${run.accounts_failed} failed` : "";
  return run.dry_run
    ? `${run.accounts_eligible} would be cleaned, ${of}${failed}`
    : `${run.accounts_cleaned} cleaned, ${of}${failed}`;
}
