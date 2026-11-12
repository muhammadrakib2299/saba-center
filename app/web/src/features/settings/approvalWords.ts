/**
 * The words for a program's request, and which ones a person still has to answer.
 * Pure, so they can be pinned (`approvalWords.test.mjs`).
 */

import type { Approval } from "../../api/client";

export const STATE_WORD: Record<string, string> = {
  pending: "waiting for you",
  approved: "approved",
  refused: "refused",
  failed: "approved — could not start",
  expired: "nobody answered",
};

export const STATE_TONE: Record<string, "good" | "neutral" | "warn" | "bad"> = {
  pending: "warn",
  approved: "good",
  refused: "neutral",
  failed: "bad",
  expired: "neutral",
};

/** What is waiting, oldest first — the order they were asked in — and the last few decided. */
export function splitRequests(
  rows: Approval[],
  keep = 6,
): { waiting: Approval[]; decided: Approval[] } {
  const waiting = rows.filter((row) => row.state === "pending").sort((a, b) => a.id - b.id);
  const decided = rows
    .filter((row) => row.state !== "pending")
    .sort((a, b) => b.id - a.id)
    .slice(0, keep);
  return { waiting, decided };
}

/** *in 12 minutes* · *in under a minute* · *any moment*. A request lapses; this says when. */
export function lapsesIn(expiresAt: string, now: number): string {
  const seconds = Math.round((new Date(expiresAt).getTime() - now) / 1000);
  if (seconds <= 0) return "any moment";
  if (seconds < 60) return "in under a minute";
  const minutes = Math.round(seconds / 60);
  return `in ${minutes} minute${minutes === 1 ? "" : "s"}`;
}

/** The numbers a request names, short enough for one line. */
export function namedNumbers(phones: string[], show = 4): string {
  if (phones.length <= show) return phones.join(", ");
  return `${phones.slice(0, show).join(", ")} and ${phones.length - show} more`;
}
