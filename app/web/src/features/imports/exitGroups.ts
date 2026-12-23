/**
 * The import's exits, one group per endpoint, counted by credential.
 *
 * A provider that varies only the password — kookeey puts the country there — gives every
 * account an exit of its own with an identical `host:port`. The scan answers with one row for
 * all the exits alike at an endpoint (same health, same reason) and says how many it stands
 * for in `credentials` (**D264**: it was a row each, 40,000 of them every second and a half
 * for the owner's import of 2026-12-23). This adds the rows of one endpoint together, and it
 * counts what each row *says* it stands for: counting rows would read forty thousand
 * credentials as one.
 *
 * Kept out of the component so it can be held to on Node (`exitGroups.test.mjs`).
 */

import type { ImportExit } from "../../api/client";

export type ExitGroup = {
  label: string;
  rows: ImportExit[];
  accounts: number;
  countries: string[];
  health: "ok" | "dead" | "degraded" | "unknown";
  credentials: number;
  failingCount: number;
  uncheckedCount: number;
  /** The one reason the failing exits share, or `""` when they give several. */
  reason: string;
  authFailed: boolean;
  /** The group's state in a word or a count: what the line's right-hand end reads. */
  said: string;
};

const stoodFor = (row: ImportExit) => row.credentials ?? 1;
const thousands = (n: number) => n.toLocaleString("en-US");

export function exitGroups(rows: readonly ImportExit[]): ExitGroup[] {
  const byEndpoint = new Map<string, { label: string; rows: ImportExit[] }>();
  for (const row of rows) {
    const label = `${row.host}:${row.port}`;
    const group = byEndpoint.get(label) ?? { label, rows: [] };
    group.rows.push(row);
    byEndpoint.set(label, group);
  }
  return [...byEndpoint.values()].map((group) => {
    const count = (some: ImportExit[]) => some.reduce((sum, row) => sum + stoodFor(row), 0);
    const healths = new Set(group.rows.map((row) => row.health));
    // The worst health wins the dot: one dead exit in a group is an outage to look at.
    const health = healths.has("dead")
      ? "dead"
      : healths.has("degraded")
        ? "degraded"
        : healths.has("unknown")
          ? "unknown"
          : "ok";
    // "Not checked yet" is not "rejected". A proxy row is created by the import and starts
    // `unknown` until `check_proxies` dials it — and that task queues *behind* every
    // verification, so for the whole of a 40-account scan the exits are simply unexamined.
    // Reading `health !== "ok"` as failure made the report announce "all rejected" about
    // exits the preview had just proved reachable (2026-08-31).
    const failing = group.rows.filter((row) => row.health === "dead" || row.health === "degraded");
    const unchecked = group.rows.filter((row) => row.health === "unknown");
    const reasons = [...new Set(failing.map((row) => row.detail).filter(Boolean))];
    const credentials = count(group.rows);
    const failingCount = count(failing);
    const uncheckedCount = count(unchecked);
    return {
      ...group,
      accounts: group.rows.reduce((sum, row) => sum + row.accounts, 0),
      countries: [...new Set(group.rows.flatMap((row) => row.countries))].sort(),
      health,
      credentials,
      failingCount,
      uncheckedCount,
      reason: reasons.length === 1 ? reasons[0] : "",
      authFailed: failing.some((row) => row.code === "auth_failed"),
      said:
        failingCount === 0 && uncheckedCount === 0
          ? "reachable"
          : failingCount === 0
            ? "not dialled yet"
            : failingCount === credentials
              ? "all rejected"
              : `${thousands(failingCount)} of ${thousands(credentials)} failing`,
    };
  });
}
