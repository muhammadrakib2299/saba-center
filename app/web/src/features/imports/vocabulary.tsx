/**
 * The words, tones and small shapes the Imports screens share.
 *
 * Kept in one file because the same fact is shown in four places — the pre-scan table, the
 * review tiles, the history row and the report modal — and four copies of "what do we call a
 * `resolves_orphan`?" is how a screen ends up contradicting itself. Everything here is a
 * translation of something the backend already says; nothing invents a state.
 */

import type { ReactNode } from "react";

import type { ImportReport, ImportScan, ImportSummary, QuarantineItem } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { cx, problemOf, type Tone } from "../../components/ui";
import { Tooltip } from "../../components/tooltip";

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
 *  password — so the preview runs a real SOCKS5 handshake. "gone" and "rejected our
 *  credentials" need different fixes, and the second is invisible to every cheaper check. */
export const EXIT_LABEL: Record<string, string> = {
  reachable: "reachable",
  auth_failed: "credentials rejected",
  refused: "refused",
  unreachable: "not answering",
  dns_failed: "will not resolve",
  no_proxy: "no proxy — your own IP",
  unsupported: "unsupported type",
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
  "retrying",
  "pending",
] as const;

export const VERDICT_LABEL: Record<string, string> = {
  alive: "alive · sellable",
  dead: "dead",
  banned: "banned",
  needs_2fa: "cloud password",
  unreachable: "unreachable",
  retrying: "getting a fresh exit",
  pending: "waiting",
};

export const VERDICT_TONE: Record<string, Tone> = {
  alive: "good",
  dead: "bad",
  banned: "bad",
  needs_2fa: "warn",
  unreachable: "warn",
  retrying: "accent",
  pending: "neutral",
};

/** The colour a verdict contributes to the outcome bar. Flat tokens, never a gradient. */
export const VERDICT_COLOR: Record<string, string> = {
  alive: "var(--c-good)",
  dead: "var(--c-bad)",
  banned: "var(--c-bad)",
  needs_2fa: "var(--c-warn)",
  unreachable: "var(--c-warn)",
  retrying: "var(--c-accent)",
  pending: "var(--c-line-strong)",
};

/* Readiness blockers used to be translated here. Two screens showed the same check —
   the Imports report and the Inventory table — and each kept its own map, so `other_sessions`
   was added to one and not the other and the same account read two different things. The
   words live in `components/readiness.ts` now; import `BLOCKER_SENTENCE` from there. */

/* ============================================================== quarantine */

/** `QuarantineReason` in the operator's words, with what it means for them. */
export const REASON_LABEL: Record<string, string> = {
  dead_session: "refused by Telegram",
  banned_account: "banned by Telegram",
  orphan_session: "no .json",
  orphan_sidecar: "no .session",
  bad_sidecar: "unreadable .json",
  bad_session: "unreadable .session",
  legacy_marker: "legacy marker",
  collision: "name collision",
};

export const REASON_TONE: Record<string, Tone> = {
  dead_session: "bad",
  banned_account: "bad",
  orphan_session: "warn",
  orphan_sidecar: "warn",
  bad_sidecar: "warn",
  bad_session: "warn",
  legacy_marker: "neutral",
  collision: "warn",
};

/** One quarantined **number**, with every file held for it. */
export type QuarantineGroup = {
  key: string;
  phoneMasked: string | null;
  reason: string;
  note: string | null;
  createdAt: string;
  importId: number | null;
  files: string[];
  ids: number[];
};

/**
 * Files → numbers.
 *
 * A refused pair puts **two** rows in quarantine — the session and its sidecar — so 58 dead
 * numbers arrive as 116 rows, and a table of 116 reads as twice the problem there is.
 *
 * The grouping key is the filename stem, not `phone_masked`. A mask is lossy and three pairs
 * in the live data collide on it (`963995271718` and `963991941718` both mask to
 * `96399…718`), so the page's own badge said **55** while the sidebar and `/health` said
 * **58** about exactly the same rows. The filename carries the number in full and is already
 * on the wire; it is used as a key and never shown in place of the mask.
 *
 * A row with no number of its own — a legacy marker, an unreadable sidecar — is its own
 * group, because there is nothing to gather it with.
 */
export function groupQuarantine(rows: QuarantineItem[]): QuarantineGroup[] {
  const stem = (filename: string) => filename.replace(/\.[^.]+$/, "");
  const groups = new Map<string, QuarantineGroup>();
  for (const row of rows) {
    const key = row.phone_masked ? `n:${stem(row.filename)}` : `f:${row.id}`;
    const group = groups.get(key);
    if (group) {
      group.files.push(row.filename);
      group.ids.push(row.id);
      // The pair is one event; the earliest row is when it happened.
      if (row.created_at < group.createdAt) group.createdAt = row.created_at;
      group.note ??= row.note;
    } else {
      groups.set(key, {
        key,
        phoneMasked: row.phone_masked,
        reason: row.reason,
        note: row.note,
        createdAt: row.created_at,
        importId: row.import_id,
        files: [row.filename],
        ids: [row.id],
      });
    }
  }
  return [...groups.values()].sort((a, b) => b.createdAt.localeCompare(a.createdAt));
}

/* ================================================================= history */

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
      body: "You stopped this import at a pair boundary. Everything copied before that is in the vault and listed below; the rest was never read. The source folder is untouched and can be imported again at any time.",
    };
  }
  if (report?.status === "failed") {
    return {
      tone: "bad" as const,
      icon: <Icon.Critical size={18} {...ICON} />,
      title: "Import failed",
      body: report.error || "The run stopped part way. Anything already copied was kept.",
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
      body: "Every item was already held or could not be paired. That is a normal result for a folder you have imported before.",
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
  const color = {
    ink: "text-ink",
    good: "text-good",
    warn: "text-warn",
    bad: "text-bad",
    accent: "text-accent",
    neutral: "text-muted",
    faint: "text-faint",
  }[tone];
  const body = (
    <>
      <p className="truncate font-mono text-xs font-medium uppercase tracking-[0.08em] text-muted">
        {label}
      </p>
      <p className={cx("mt-1 font-mono text-2xl font-medium leading-none tabular-nums", color)}>
        {value}
      </p>
      {sub && <p className="mt-1 line-clamp-2 text-xs leading-snug text-muted">{sub}</p>}
    </>
  );
  const base = "rounded-[7px] border border-line bg-sunken px-3 py-2 text-left";
  return onClick ? (
    <Tooltip tip={title}>
      <button type="button" onClick={onClick} className={cx(base, "press hover:border-line-strong hover:bg-surface")}>
        {body}
      </button>
    </Tooltip>
  ) : (
    <Tooltip tip={title}>
      <div className={base}>
        {body}
      </div>
    </Tooltip>
  );
}
