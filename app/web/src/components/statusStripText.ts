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
};

export type StripText = { left: string; right: string; tone: "good" | "bad" | "muted" };

export function stripText(
  health: StripHealth | undefined,
  state: "loading" | "error" | "ok",
  port: number,
): StripText {
  if (state === "error") return { left: "not answering", right: "", tone: "bad" };
  if (state === "loading" || !health) return { left: "checking…", right: "", tone: "muted" };
  const left = [
    `online :${port}`,
    health.worker_running ? "worker running" : "worker stopped",
    health.safe_mode ? "safe mode on" : "safe mode off",
  ].join(" · ");
  const counts =
    typeof health.alive === "number"
      ? `${health.alive} alive / ${health.accounts} accounts`
      : `${health.accounts} accounts`;
  return { left, right: `${counts} · v${health.version}`, tone: "good" };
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
