/**
 * The words and links of the hub's pages (H-16, D220), kept apart from the screens so the node
 * tests can hold them.
 *
 * Pure: no React, no fetching.
 */

/** Where installations are revoked: the website owns them (HB-14). */
export const WEBSITE = "https://sabamobela.com";

export type HubTab =
  | "overview"
  | "deliveries"
  | "accounts"
  | "assignments"
  | "clients"
  | "installations"
  | "log"
  | "alerts";

export const HUB_TABS: { value: HubTab; label: string; path: string }[] = [
  { value: "overview", label: "Overview", path: "/hub" },
  { value: "deliveries", label: "Deliveries", path: "/hub/deliveries" },
  { value: "accounts", label: "Accounts", path: "/hub/accounts" },
  { value: "assignments", label: "Assignments", path: "/hub/assignments" },
  { value: "clients", label: "Clients", path: "/hub/clients" },
  { value: "installations", label: "Installations", path: "/hub/installations" },
  { value: "log", label: "Event log", path: "/hub/log" },
  { value: "alerts", label: "Alerts", path: "/hub/alerts" },
];

/** The tab a path opens: anything under `/hub` that is not a tab of its own is the overview. */
export function tabOf(path: string): HubTab {
  if (path === "/hub/installations" || path.startsWith("/hub/installations/")) return "installations";
  if (path === "/hub/log" || path.startsWith("/hub/log/")) return "log";
  if (path === "/hub/deliveries" || path.startsWith("/hub/deliveries/")) return "deliveries";
  if (path === "/hub/clients" || path.startsWith("/hub/clients/")) return "clients";
  if (path === "/hub/alerts" || path.startsWith("/hub/alerts/")) return "alerts";
  if (path === "/hub/accounts" || path.startsWith("/hub/accounts/")) return "accounts";
  if (path === "/hub/assignments" || path.startsWith("/hub/assignments/")) return "assignments";
  return "overview";
}

/** An installation id shortened for a narrow column: its start and its end, never its middle. */
export function shortId(id: string, keep = 6): string {
  return id.length <= keep * 2 + 1 ? id : `${id.slice(0, keep)}…${id.slice(-keep)}`;
}

/** Where a person manages an installation on the website: a client's under the client, the
 *  team's under the team. */
export function manageUrl(installation: { kind: "client" | "team"; tenant_id: string | null }): string {
  if (installation.kind === "client" && installation.tenant_id) {
    return `${WEBSITE}/admin/customers/${encodeURIComponent(installation.tenant_id)}`;
  }
  return `${WEBSITE}/admin/team`;
}

/** The family of an event type, for its colour and its filter: `sale.completed` is a `sale`. */
export function familyOf(type: string): string {
  const dot = type.indexOf(".");
  return dot > 0 ? type.slice(0, dot) : type;
}

/** What the log's type box asks the hub for: a word alone is a family (`sale` → `sale.`), a
 *  dotted type is that type, blank is everything. */
export function typeFilter(typed: string): string | undefined {
  const clean = typed.trim().toLowerCase();
  if (!clean) return undefined;
  return clean.includes(".") ? clean : `${clean}.`;
}

/** An event's data in one line, for the log's row: its first few keys, short. */
export function dataLine(data: Record<string, unknown>, max = 90): string {
  const parts = Object.entries(data).map(([key, value]) => {
    const shown = typeof value === "string" ? value : JSON.stringify(value);
    return `${key}: ${shown}`;
  });
  const line = parts.join(" · ");
  return line.length > max ? `${line.slice(0, max - 1)}…` : line;
}

/** Fourteen days of the log as bars, every day present (a quiet day is a zero, not a gap). */
export function lastFourteenDays(
  byDay: { day: string; count: number }[],
  today: Date = new Date(),
): { label: string; value: number }[] {
  const counts = new Map(byDay.map((row) => [row.day, row.count]));
  const days: { label: string; value: number }[] = [];
  for (let back = 13; back >= 0; back -= 1) {
    const day = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate() - back));
    const key = day.toISOString().slice(0, 10);
    days.push({ label: key.slice(5), value: counts.get(key) ?? 0 });
  }
  return days;
}

/** A size in the unit that reads best: 950 B, 12.4 KB, 3.1 MB, 1.2 GB. */
export function bytes(count: number): string {
  if (count < 1024) return `${count} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let value = count / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(value < 10 ? 1 : 0)} ${units[unit]}`;
}

/** A batch's state in a word, and the tone to draw it in. */
export function batchState(state: string): { label: string; tone: "good" | "warn" | "bad" | "neutral" | "accent" } {
  switch (state) {
    case "open":
      return { label: "Arriving", tone: "neutral" };
    case "received":
      return { label: "Waiting", tone: "accent" };
    case "processing":
      return { label: "Checking", tone: "accent" };
    case "done":
      return { label: "Done", tone: "good" };
    case "failed":
      return { label: "Failed", tone: "bad" };
    default:
      return { label: state, tone: "neutral" };
  }
}

/** The limits a client works under, in the order and words a screen shows them. */
export const LIMIT_FIELDS: { key: "files_per_batch" | "bytes_per_batch" | "batches_per_day" | "batches_per_day_per_computer" | "open_batches_per_computer"; label: string; unit: "count" | "bytes" }[] = [
  { key: "files_per_batch", label: "Files a batch", unit: "count" },
  { key: "bytes_per_batch", label: "Size a batch", unit: "bytes" },
  { key: "batches_per_day", label: "Batches a day", unit: "count" },
  { key: "batches_per_day_per_computer", label: "Batches a day, a computer", unit: "count" },
  { key: "open_batches_per_computer", label: "Open at once, a computer", unit: "count" },
];

/** What an alert is about, in a few words. */
export function alertWords(kind: string): string {
  if (kind === "limits.changed") return "Limits changed";
  if (kind.startsWith("limit.")) return "A limit refused a client";
  return kind.replace(/[._]/g, " ");
}


/** The states an account at the hub moves through (H-30), in the order a screen lists them. */
export const ACCOUNT_STATES = ["available", "leased", "review", "quarantined", "done", "gone"] as const;
export type AccountState = (typeof ACCOUNT_STATES)[number];

/** An account's state in a word, and the tone to draw it in. */
export function accountState(state: string): { label: string; tone: "good" | "warn" | "bad" | "neutral" | "accent" } {
  switch (state) {
    case "available":
      return { label: "Free", tone: "good" };
    case "leased":
      return { label: "Being worked", tone: "accent" };
    case "review":
      return { label: "In review", tone: "warn" };
    case "quarantined":
      return { label: "Held", tone: "bad" };
    case "done":
      return { label: "Done", tone: "neutral" };
    case "gone":
      return { label: "Gone", tone: "bad" };
    default:
      return { label: state, tone: "neutral" };
  }
}

/** A number as staff see it: its last digits only, never the whole (D223). */
export function phoneTail(tail: string): string {
  return tail ? `…${tail}` : "…";
}

/** How long a live lease has left, in the largest whole unit: "4 min", "40 s", "ran out". */
export function timeLeft(expiresAt: string | null, now: Date = new Date()): string {
  if (!expiresAt) return "";
  const seconds = Math.floor((new Date(expiresAt).getTime() - now.getTime()) / 1000);
  if (!Number.isFinite(seconds)) return "";
  if (seconds <= 0) return "ran out";
  if (seconds < 90) return `${seconds} s`;
  return `${Math.round(seconds / 60)} min`;
}

/** Why a lease ended, in a few words. */
export function leaseEnd(reason: string | null, outcome: string | null): string {
  if (reason === "completed") return outcome === "gone" ? "Finished: gone" : "Finished";
  if (reason === "released") return "Given back";
  if (reason === "silent") return "Ran out: the computer went silent";
  if (reason === "holder_revoked") return "Its computer was signed out for good";
  return reason ? reason.replace(/_/g, " ") : "";
}
