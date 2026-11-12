/**
 * What the status strip at the foot of the window says. Pure, so the sentence can be pinned.
 *
 * The strip reports facts it has just been told: the port it is talking to, whether the worker
 * is taking work, whether safe mode is on, and the counts and version `/health` returned. When
 * `/health` fails it says so and nothing else — a green word over old numbers is a lie.
 */

import type { Health } from "../api/client";

export type StripHealth = Pick<Health, "version" | "safe_mode" | "accounts" | "worker_running"> & {
  /** `account-stats.by_liveness.alive`, merged in by the caller once it is known. */
  alive?: number;
  /** What `/health` says is wrong, one sentence each (review W6). Absent from an older server. */
  problems?: string[];
};

export type StripText = {
  left: string;
  right: string;
  tone: "good" | "bad" | "muted";
  /** The problems themselves, for the hover. Only set when there are some. */
  title?: string;
};

export function stripText(
  health: StripHealth | undefined,
  state: "loading" | "error" | "ok",
  port: number,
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
  ].join(" · ");
  const counts =
    typeof health.alive === "number"
      ? `${health.alive} alive / ${health.accounts} accounts`
      : `${health.accounts} accounts`;
  const right = `${counts} · v${health.version}`;
  if (problems.length) return { left, right, tone: "bad", title: problems.join("\n") };
  return { left, right, tone: "good" };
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
