/**
 * The words and links of the hub's pages (H-16, D220), kept apart from the screens so the node
 * tests can hold them.
 *
 * Pure: no React, no fetching.
 */

/** Where installations are revoked: the website owns them (HB-14). */
export const WEBSITE = "https://sabamobela.com";

export type HubTab = "overview" | "installations" | "log";

export const HUB_TABS: { value: HubTab; label: string; path: string }[] = [
  { value: "overview", label: "Overview", path: "/hub" },
  { value: "installations", label: "Installations", path: "/hub/installations" },
  { value: "log", label: "Event log", path: "/hub/log" },
];

/** The tab a path opens: anything under `/hub` that is not a tab of its own is the overview. */
export function tabOf(path: string): HubTab {
  if (path === "/hub/installations" || path.startsWith("/hub/installations/")) return "installations";
  if (path === "/hub/log" || path.startsWith("/hub/log/")) return "log";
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
