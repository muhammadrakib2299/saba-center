/**
 * What the status strip at the foot of the window says. Pure, so the sentence can be pinned.
 *
 * The strip reports facts it has just been told: the port it is talking to, whether the worker
 * is taking work, whether safe mode is on, and the counts and version `/health` returned. When
 * `/health` fails it says so and nothing else — a green word over old numbers is a lie.
 */

import type { Health } from "../api/client";

export type StripHealth = Pick<Health, "version" | "safe_mode" | "accounts" | "worker_running"> & {
  /** A development instance on the in-memory Telegram (it used to be a banner across the top). */
  telegram_fake?: boolean;
  /** `account-stats.by_liveness.alive`, merged in by the caller once it is known. */
  alive?: number;
  /** What `/health` says is wrong, one sentence each (review W6). Absent from an older server. */
  problems?: string[];
};

/** The session's part: signed in on the password alone, because the sign-in server could not
 *  be reached — a banner across every page until 2026-11-13, a word in the strip now. */
export type StripSession = { signed_in_offline: boolean; offline_until: string | null };

export type StripText = {
  left: string;
  right: string;
  tone: "good" | "warn" | "bad" | "muted";
  /** The problems themselves, for the hover. Only set when there are some. */
  title?: string;
};

export function stripText(
  health: StripHealth | undefined,
  state: "loading" | "error" | "ok",
  port: number,
  session?: StripSession,
): StripText {
  if (state === "error") return { left: "not answering", right: "", tone: "bad" };
  if (state === "loading" || !health) return { left: "checking…", right: "", tone: "muted" };
  // `/health` used to say "ok" whatever was true, and this strip was green with it. The
  // server now names what is wrong; the strip counts it, goes red, and the hover says which.
  const problems = health.problems ?? [];
  const left = [
    `online :${port}`,
    health.worker_running ? "worker running" : "worker stopped",
    health.safe_mode ? "safe mode on" : "safe mode off",
    ...(problems.length ? [`${problems.length} problem${problems.length === 1 ? "" : "s"}`] : []),
    ...(session?.signed_in_offline ? [offlineWords(session.offline_until)] : []),
    ...(health.telegram_fake ? ["Telegram simulated"] : []),
  ].join(" · ");
  const counts =
    typeof health.alive === "number"
      ? `${health.alive} alive / ${health.accounts} accounts`
      : `${health.accounts} accounts`;
  const right = `${counts} · v${health.version}`;
  if (problems.length) return { left, right, tone: "bad", title: problems.join("\n") };
  if (session?.signed_in_offline) {
    return {
      left,
      right,
      tone: "warn",
      title: "Signed in offline — the sign-in server could not be reached. Connect and sign in again.",
    };
  }
  return { left, right, tone: "good" };
}

/** "offline sign-in", and by when to sign in again if the server said. */
function offlineWords(until: string | null): string {
  if (!until) return "offline sign-in";
  const day = new Date(until);
  return Number.isNaN(day.getTime())
    ? "offline sign-in"
    : `offline sign-in until ${day.toLocaleDateString(undefined, { day: "numeric", month: "short" })}`;
}

/** `/health` polls every 15 s; an answer older than three polls is as good as none. */
export const STALE_AFTER_MS = 45_000;

/** The strip's state from the health query's own, with a slow server counted as down. */
export function stripState(
  query: { isPending: boolean; isError: boolean; dataUpdatedAt: number },
  now: number,
): "loading" | "error" | "ok" {
  if (query.isError) return "error";
  if (query.isPending) return "loading";
  return now - query.dataUpdatedAt > STALE_AFTER_MS ? "error" : "ok";
}
