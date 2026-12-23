/**
 * The words, tones and small shapes the Imports screens share.
 *
 * Kept in one file because the same fact is shown in four places — the pre-scan table, the
 * review tiles, the history row and the report modal — and four copies of "what do we call a
 * `resolves_orphan`?" is how a screen ends up contradicting itself. Everything here is a
 * translation of something the backend already says; nothing invents a state.
 */

import type { ReactNode } from "react";

import type { ImportReport, ImportScan, ImportSummary } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import {
  Stat,
  cx,
  problemOf,
  type Tone,
} from "../../components/ui";
import { Tooltip } from "../../components/tooltip";
import { folderParts } from "./manyFolders";

/* ============================================================ error messages */

/** A message for anything that can be thrown.
 *
 *  `request()` only wraps *HTTP* failures in an `ApiError`; a connection reset rejects with
 *  a plain `TypeError`, which has no `.problem`. Reading `problem.problem.detail` on one of
 *  those threw during render and, with no boundary, blanked the whole app — on the page an
 *  operator uses while the backend is busy copying files. */
export function problemDetail(error: unknown): string {
  return (
    problemOf(error)?.detail ??
    (error instanceof Error ? error.message : "") ??
    "That did not work."
  );
}

/* ================================================================ pre-scan */

/** `ImportPreviewItem.status` in the operator's words. */
export const PREVIEW_LABEL: Record<string, string> = {
  new: "new",
  duplicate: "already held",
  reimport: "re-import",
  resolves_orphan: "completes a pair",
  orphan: "half a pair",
  unreadable: "unreadable",
  incomplete: "cannot dial",
  legacy: "legacy marker",
};

export const PREVIEW_TONE: Record<string, Tone> = {
  new: "good",
  resolves_orphan: "good",
  reimport: "good",
  duplicate: "neutral",
  orphan: "warn",
  legacy: "warn",
  unreadable: "bad",
  incomplete: "bad",
};

/**
 * The pre-scan's five groups, in the order a person triages them.
 *
 * `resolves_orphan` is folded into **new** on purpose: it is a pair that will enter stock,
 * which is the only distinction that changes what the operator does next. The preview
 * reports it separately as `resolves_orphans` and the review says so in words.
 * `reimport` is a dead/banned row being taken in again — also stock, so it sits in New too.
 */
export const PREVIEW_GROUPS = [
  { key: "new", label: "New", tone: "good" as Tone, statuses: ["new", "resolves_orphan", "reimport"] },
  { key: "duplicate", label: "Already held", tone: "neutral" as Tone, statuses: ["duplicate"] },
  { key: "orphan", label: "Half a pair", tone: "warn" as Tone, statuses: ["orphan"] },
  { key: "incomplete", label: "Cannot dial", tone: "bad" as Tone, statuses: ["incomplete"] },
  { key: "unreadable", label: "Unreadable", tone: "bad" as Tone, statuses: ["unreadable", "legacy"] },
] as const;

/** What the exit answered when the preview dialled Telegram through it.
 *
 *  A bare TCP connect proves almost nothing — a dead exit accepts TCP and so does a wrong
 *  password — so the preview runs a real SOCKS5 handshake and waits for Telegram's answer. "gone" and "rejected our
 *  credentials" need different fixes, and the second is invisible to every cheaper check. */
export const EXIT_LABEL: Record<string, string> = {
  reachable: "reachable",
  no_telegram: "does not carry Telegram",
  auth_failed: "credentials rejected",
  refused: "refused",
  unreachable: "not answering",
  dns_failed: "will not resolve",
  no_proxy: "no proxy — your own IP",
  unsupported: "unsupported type",
  not_connected: "proxy account not connected — not dialled",
};

/* ================================================================== import */

/** `ImportItem.outcome` — the database's word for an outcome, and the operator's. */
export const OUTCOME_LABEL: Record<string, string> = {
  imported: "taken in",
  duplicate: "already held",
  quarantined: "broken",
  resolved: "completed a pair",
};

export const OUTCOME_TONE: Record<string, Tone> = {
  imported: "good",
  resolved: "good",
  duplicate: "neutral",
  quarantined: "warn",
};

/* ============================================================= health scan */

/** `ImportScan.outcomes` keys — the verify verdicts, in the order they are worth reading. */
export const VERDICT_ORDER = [
  "alive",
  "dead",
  "banned",
  "needs_2fa",
  "unreachable",
  "no_exit",
  "wrong_number",
  "retrying",
  "pending",
  "stopped",
] as const;

export const VERDICT_LABEL: Record<string, string> = {
  alive: "alive · sellable",
  dead: "dead",
  banned: "banned",
  needs_2fa: "cloud password",
  unreachable: "unreachable",
  // Not dialled: it would have gone out from this machine's own IP (review T2).
  no_exit: "no exit — not dialled",
  // The session signs in, but as a different number than the pair is saved under (review I7).
  wrong_number: "another number's session",
  retrying: "getting a fresh exit",
  pending: "waiting",
  // Withdrawn by *Stop importing* before it ran — neither a verdict nor a wait.
  stopped: "not dialled",
};

export const VERDICT_TONE: Record<string, Tone> = {
  alive: "good",
  dead: "bad",
  banned: "bad",
  needs_2fa: "warn",
  unreachable: "warn",
  no_exit: "warn",
  wrong_number: "warn",
  retrying: "accent",
  pending: "neutral",
  stopped: "neutral",
};

/** The colour a verdict contributes to the outcome bar. Flat tokens, never a gradient. */
export const VERDICT_COLOR: Record<string, string> = {
  alive: "var(--c-good)",
  dead: "var(--c-bad)",
  banned: "var(--c-bad)",
  needs_2fa: "var(--c-warn)",
  unreachable: "var(--c-warn)",
  no_exit: "var(--c-warn)",
  wrong_number: "var(--c-warn)",
  retrying: "var(--c-accent)",
  pending: "var(--c-line-strong)",
  stopped: "var(--c-line-strong)",
};

/* Readiness blockers used to be translated here. Two screens showed the same check —
   the Imports report and the Inventory table — and each kept its own map, so `other_sessions`
   was added to one and not the other and the same account read two different things. The
   words live in `components/readiness.ts` now; import `BLOCKER_SENTENCE` from there. */

/* ============================================================== quarantine */

/**
 * An import run's status as a person reads it.
 *
 * The run row carries three: `running`, `completed`, `failed`. **Cancelled** is a fourth that
 * the database records inside the third — `cancel_task` writes `error = "cancelled by
 * operator"` and closes the row — and telling an operator their own cancellation "failed" is
 * a lie the data does not require.
 */
export function importStatus(row: { status: string; operator_note?: string | null }, error?: string | null): {
  key: "running" | "completed" | "failed" | "cancelled";
  label: string;
  tone: Tone;
} {
  if (row.status === "running") return { key: "running", label: "running", tone: "accent" };
  if (row.status === "cancelled" || (row.status === "failed" && isCancellation(error))) {
    return { key: "cancelled", label: "stopped", tone: "neutral" };
  }
  if (row.status === "failed") return { key: "failed", label: "failed", tone: "bad" };
  return { key: "completed", label: "completed", tone: "good" };
}

/** Was this run's `error` written by the operator's own Cancel rather than by a fault? */
export function isCancellation(error?: string | null): boolean {
  return (error ?? "").startsWith("cancelled by");
}

/** How far a cancelled run got, read out of its `error`: the importer closes a stopped run
 *  with "cancelled by the operator after N of M pairs". Null while the row still carries the
 *  sentence `cancel_task` wrote the moment the button was pressed — the importer rewrites it
 *  at the next pair — or for a task that never started. */
export function cancelledAfter(error?: string | null): { done: number; of: number } | null {
  const match = /after (\d+) of (\d+) pairs/.exec(error ?? "");
  return match ? { done: Number(match[1]), of: Number(match[2]) } : null;
}

/** What a cancelled run did, said honestly. A running import cannot be interrupted inside
 *  a pair; it stops at the next one, and every pair before that is in the vault and in
 *  inventory. The old text here — "stopped before the worker started it" — was only ever
 *  true of a task cancelled while still queued. */
export function cancelledSummary(error?: string | null): string {
  const progress = cancelledAfter(error);
  if (progress) return `stopped after ${progress.done} of ${progress.of}; what was copied stays`;
  return "stopped; what was copied stays";
}

/** `02 Sep 2026` — the day, unambiguous about the month so 02/09 and 09/02 cannot be read
 *  for each other. Locale-independent on purpose: the operator works across four countries. */
/** `1.4 s` · `48 s` · `1m 52s`. */
export function elapsed(ms: number): string {
  if (!Number.isFinite(ms) || ms < 0) return "";
  if (ms < 10_000) return `${(ms / 1000).toFixed(1)} s`;
  const seconds = Math.round(ms / 1000);
  if (seconds < 60) return `${seconds} s`;
  return `${Math.floor(seconds / 60)}m ${String(seconds % 60).padStart(2, "0")}s`;
}

/** How long a run took. Blank while it is still going. */
export function duration(startedAt: string, finishedAt: string | null): string {
  if (!finishedAt) return "";
  return elapsed(new Date(finishedAt).getTime() - new Date(startedAt).getTime());
}

/** The three ways a delivery can end, for the history row's bar. */
export function outcomeParts(row: ImportSummary) {
  return [
    { label: "admitted", value: row.admitted, color: "var(--c-good)" },
    { label: "already held", value: row.duplicates_skipped, color: "var(--c-line-strong)" },
    { label: "dead or broken", value: row.refused, color: "var(--c-warn)" },
  ];
}

/* ================================================================ verdict */

/** What actually happened, said in the order it matters: admitted, then why not. */
export function verdictOf(report: ImportReport | null, scan: ImportScan | undefined) {
  if (report?.status === "cancelled" || (report?.status === "failed" && isCancellation(report.error))) {
    // A cancellation lives in the run's `error` — `cancel_task` writes it and closes the row,
    // the importer rewrites it with the count once it has stopped — and the server reports it
    // as its own status now. Telling operators their own cancellation "failed" is a lie the
    // data does not require.
    const progress = cancelledAfter(report.error);
    return {
      tone: "neutral" as const,
      icon: <Icon.Ok size={18} {...ICON} />,
      title: progress ? `Stopped after ${progress.done} of ${progress.of} pairs` : "Stopped",
      body: "What was copied is in the vault and listed below; the folder is untouched and can be imported again",
    };
  }
  if (report?.status === "failed") {
    return {
      tone: "bad" as const,
      icon: <Icon.Critical size={18} {...ICON} />,
      title: "Import failed",
      body: report.error || "It stopped part way; what was copied is kept",
    };
  }
  // Since §262 `admitted` and `rejected` are counted off the rows, by the History table's
  // own rule: a refused number keeps its row (D69), set aside under Dead — it used to be read
  // from the quarantine table D69 stopped writing, and the verdict said "All 43 admitted"
  // beside 36 dead.
  const admitted = scan?.admitted ?? report?.imported ?? 0;
  const custody = scan?.total ?? report?.found ?? 0;
  const rejected = scan?.rejected ?? 0;
  // Admitted, and parked: a number the scan found a cloud password on is inventory that
  // cannot go out for a week, and a verdict that calls it "proved it still signs in" without
  // saying so is the sentence that sent the operator to Active Stock to look for it.
  const locked = scan?.outcomes?.needs_2fa ?? 0;
  const parked =
    locked > 0
      ? ` ${locked} ${locked === 1 ? "carries" : "carry"} a cloud password nobody here holds and ${
          locked === 1 ? "is" : "are"
        } in 2FA Waiting with the reset queued.`
      : "";
  // Known before the dial: the registrator saved these at the cloud-password wall and never
  // signed in (§240). Said beside the refusal, so "Telegram refused 36" does not read as
  // thirty-six sessions that died since the delivery — **and not as a subset of it**, which
  // it was worded as and is not: this is counted over everything the delivery brought in,
  // the refusal is counted after the dial, and a wall session that verifies alive is in the
  // first and not the second.
  const walled = scan?.twofa_wall ?? 0;
  const atTheWall =
    walled > 0
      ? ` ${walled} of the numbers this delivery brought in ${walled === 1 ? "was" : "were"} saved at the cloud-password wall by the registrator — never signed in.`
      : "";

  if (report && report.imported === 0 && report.found > 0) {
    return {
      tone: "neutral" as const,
      icon: <Icon.Ok size={18} {...ICON} />,
      title: "Nothing new arrived",
      body: "Every item was already held or could not be paired, as for a folder imported before",
    };
  }
  // The operator stopped the scan (2026-11-09): the rows not dialled are neither admitted
  // nor refused — they are unasked, and the verdict must not call them either. Said before
  // the refusal verdicts, which would otherwise read every unasked row as kept.
  const stopped = scan?.stopped ?? 0;
  if (stopped > 0 && scan?.done) {
    const asked = custody - stopped;
    return {
      tone: "neutral" as const,
      icon: <Icon.Ok size={18} {...ICON} />,
      title: `Stopped — ${stopped} of ${custody} not dialled`,
      body: `You stopped the scan: ${asked} ${asked === 1 ? "was" : "were"} checked${
        rejected > 0 ? ` and Telegram refused ${rejected}` : ""
      }; the ${stopped} not dialled ${stopped === 1 ? "stays" : "stay"} unverified until Scan again.${parked}`,
    };
  }
  if (custody > 0 && admitted === 0) {
    return {
      tone: "bad" as const,
      icon: <Icon.Alert size={18} {...ICON} />,
      title: `None of the ${custody} could be kept`,
      body: `Telegram refused ${rejected || custody}.${atTheWall} Each is on Inventory under Dead, with Telegram's words on the row and its files kept — nothing was lost, but there is no new stock.`,
    };
  }
  if (rejected > 0) {
    return {
      tone: "warn" as const,
      icon: <Icon.Alert size={18} {...ICON} />,
      title: `${admitted} of ${custody} admitted`,
      body: `Telegram refused ${rejected}.${atTheWall} Custody and admission are separate: the pairs were copied safely, and the refused ones are on Inventory under Dead, with Telegram's words on each row.${parked}`,
    };
  }
  return {
    tone: "good" as const,
    icon: <Icon.Ok size={18} {...ICON} />,
    title: admitted === custody ? `All ${custody} admitted` : `${admitted} of ${custody} admitted`,
    body: `Every account Telegram accepted is in inventory and has proved it still signs in.${parked}`,
  };
}

/* ================================================================== atoms */

/** `12 taken in` — a count and what it counts, greyed when it is zero. */
export function Outcome({
  label,
  value,
  tone,
  title,
}: {
  label: string;
  value: number;
  tone: Tone;
  title?: string;
}) {
  const color = {
    good: "text-good",
    warn: "text-warn",
    bad: "text-bad",
    accent: "text-accent",
    info: "text-info",
    neutral: "text-muted",
  }[tone];
  return (
    <Tooltip tip={title}>
      <span className="inline-flex items-center gap-1.5">
        <span className={cx("font-mono font-semibold tabular-nums", value ? color : "text-faint")}>
          {value}
        </span>
        <span className="text-muted">{label}</span>
      </span>
    </Tooltip>
  );
}

/** A folder by its own name, with where it is beneath: History's way of showing a source, for
 *  the table of several folders and the queue (D264). The folders of one delivery differ in
 *  their last part, so a path cut at its end drew twelve rows alike. The whole path is the tip. */
export function FolderName({ path, className }: { path: string; className?: string }) {
  const { name, parent } = folderParts(path);
  return (
    <Tooltip tip={path}>
      <span className={cx("block min-w-0", className)}>
        <span className="block truncate font-mono text-xs text-ink">{name || path}</span>
        {parent && <span className="block truncate text-2xs leading-tight text-faint">{parent}</span>}
      </span>
    </Tooltip>
  );
}

/** A figure with a caption. The report modal's unit of measure. */
export function Tile({
  label,
  value,
  sub,
  tone = "ink",
  onClick,
  title,
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  tone?: "ink" | "good" | "warn" | "bad" | "neutral" | "faint" | "accent";
  onClick?: () => void;
  title?: string;
}) {
  // The import's figures are the app's own tiles (`Stat`), not a second look-alike.
  const statTone = tone === "ink" || tone === "faint" ? "neutral" : tone;
  return <Stat label={label} value={value} sub={sub} tone={statTone} onClick={onClick} hint={title} />;
}
