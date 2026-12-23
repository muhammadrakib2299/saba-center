/**
 * *Connects → Proxy*, for an inventory of any size (**D264**).
 *
 * The panel read every exit in service and filtered, counted and searched them in the browser.
 * After an import of 40,000 accounts that list is 40,000 rows: the request for it kept the
 * server busy for a minute, it was asked every thirty seconds, and no browser draws a table
 * that long. The list is now a page of rows (`GET /proxies`, at most five hundred, the failing
 * first when not all fit), the counts are the server's (`GET /proxies/counts`), and a filter is
 * a question to the server — so *Failing* lists the failing exits wherever they fall.
 *
 * What the panel asks, and what it says of the answers, is decided here in plain functions:
 * no React, no fetch, so Node can hold it to its word (`exitList.test.mjs`).
 */

import type { ProxyCheckQueued, ProxyCounts, ProxyRow } from "../../api/client";

export type ExitFilters = {
  tab: "all" | "ok" | "failing" | "untested" | "saved";
  protocol: "all" | "socks5" | "http";
  provider: "all" | "kookeey" | "nodemaven";
  usage: "all" | "in_use" | "idle";
  search: string;
};

export const NO_FILTERS: ExitFilters = {
  tab: "all",
  protocol: "all",
  provider: "all",
  usage: "all",
  search: "",
};

/** What `GET /proxies` and `GET /proxies/counts` take. */
export type ExitQuery = {
  health?: "ok" | "failing" | "untested";
  saved?: boolean;
  kind?: "socks5" | "http";
  provider?: "kookeey" | "nodemaven";
  usage?: "in_use" | "idle";
  q?: string;
  limit?: number;
};

/** The filters as the server is asked them. Nothing chosen asks for nothing. */
export function exitQuery(filters: ExitFilters): ExitQuery {
  const asked: ExitQuery = {};
  if (filters.tab === "saved") asked.saved = true;
  else if (filters.tab !== "all") asked.health = filters.tab;
  if (filters.protocol !== "all") asked.kind = filters.protocol;
  if (filters.provider !== "all") asked.provider = filters.provider;
  if (filters.usage !== "all") asked.usage = filters.usage;
  const search = filters.search.trim();
  if (search) asked.q = search;
  return asked;
}

/** Is anything narrowing the list? */
export function filtering(filters: ExitFilters): boolean {
  return Object.keys(exitQuery(filters)).length > 0;
}

export type ExitTab = {
  value: ExitFilters["tab"];
  label: string;
  count: number;
  tone?: "good" | "bad";
};

/**
 * The tabs, with the server's counts of every exit.
 *
 * *Failing* is dead or degraded, and that is also what the tab lists. It used to list every
 * exit that was not answering, the untested among them, under a figure that left those out:
 * straight after a large import that was forty thousand rows beneath a badge reading 0. The
 * untested have a tab of their own, shown when there are any, as *Saved* is.
 */
export function exitTabs(counts: ProxyCounts | undefined): ExitTab[] {
  const ok = counts?.ok ?? 0;
  const failing = (counts?.dead ?? 0) + (counts?.degraded ?? 0);
  const tabs: ExitTab[] = [
    { value: "all", label: "All", count: counts?.total ?? 0 },
    { value: "ok", label: "Answering", count: ok, tone: ok ? "good" : undefined },
    { value: "failing", label: "Failing", count: failing, tone: failing ? "bad" : undefined },
  ];
  if ((counts?.unknown ?? 0) > 0) tabs.push({ value: "untested", label: "Not tested", count: counts?.unknown ?? 0 });
  if ((counts?.saved ?? 0) > 0) tabs.push({ value: "saved", label: "Saved", count: counts?.saved ?? 0 });
  return tabs;
}

const thousands = (n: number) => n.toLocaleString("en-US");

/** The line over a list that does not carry every exit that matches, or `""` when it does. */
export function exitsLeftOutSaid(shown: number, matching: number, filtered: boolean): string {
  if (matching <= shown) return "";
  return filtered
    ? `Showing ${thousands(shown)} of the ${thousands(matching)} exits that match, the failing first — search or filter to narrow them`
    : `Showing ${thousands(shown)} of ${thousands(matching)} exits, the failing first — the counts are of every exit`;
}

/**
 * Whether the rows on screen are every exit that matches. Only then may the table put them in
 * an order of its own: over a list that was cut, *the busiest* would be the busiest of the
 * five hundred that arrived (review, 2026-12-23). Until the counts arrive nothing is known to
 * be left out.
 */
export function everyExitIsShown(shown: number, matching: number | undefined): boolean {
  return matching === undefined || matching <= shown;
}

/**
 * The order the table may put the rows in: the one that was chosen, while every matching exit
 * is on the screen, and none over a list that is cut. A table keeps the order it was given; one
 * chosen over sixty exits would go on ordering the five hundred of forty thousand that arrive
 * when a filter is cleared, with no heading left to clear it by.
 */
export function orderOfExits<S>(chosen: S | null, whole: boolean): S | null {
  return whole ? chosen : null;
}

/**
 * The ticks that are still on a row. A filter, a search or someone retiring an exit takes
 * rows off the list, and a tick left on one of them was counted in the bar while *Copy* and
 * *Retire* passed it over. The same set comes back when nothing leaves, so that the page is
 * not drawn again for nothing.
 */
export function ticksStillShown<T extends string>(ticked: Set<T>, rows: readonly { id: number }[]): Set<T> {
  if (ticked.size === 0) return ticked;
  const shown = new Set(rows.map((row) => String(row.id)));
  const kept = new Set<T>();
  for (const id of ticked) if (shown.has(id)) kept.add(id);
  return kept.size === ticked.size ? ticked : kept;
}

/** What *Check exits* answered: the rows it dialled, or — past what one request can dial —
 *  that the check was queued. `ok` is whether the toast is good news. */
export function checkSaid(
  answer: Pick<ProxyRow, "health">[] | ProxyCheckQueued,
): { ok: boolean; title: string; body: string } {
  if (Array.isArray(answer)) {
    const dead = answer.filter((row) => row.health === "dead").length;
    return dead
      ? { ok: false, title: "Exits are down", body: `${dead} of ${answer.length} not answering` }
      : { ok: true, title: "Exits answering", body: `${answer.length} checked` };
  }
  if (answer.already_queued) {
    return {
      ok: true,
      title: "Already checking",
      body: `An earlier check of the ${thousands(answer.exits)} exits is still being worked through`,
    };
  }
  return {
    ok: true,
    title: `Checking ${thousands(answer.exits)} exits`,
    body:
      answer.queued > 1
        ? `Queued in ${answer.queued} parts, the failing first — each row says when it was last checked`
        : "Queued — each row says when it was last checked",
  };
}
