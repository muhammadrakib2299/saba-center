/**
 * Inventory's filter, sort, preset, and saved-view URL state — pure, so every rule is pinned.
 *
 * Fixes five historical InventoryPage issues:
 * 1. Client-side sort (`col.sort`, e.g. Worth) was shadowed by the default `sortParam` (`-imported_at`).
 * 2. Country + Ambiguous ANDed to empty; now `"ambiguous"` rides naturally inside `country[]`.
 * 3. Health options (`fresh`, `proxy_*`) were dropped by `onColumnFilters`.
 * 4. Duplicate chips appeared for `has_2fa`, `stale`, and `ambiguous`.
 * 5. *Clear all* wiped the entire URL including `run` (closing an open console), `size`, `sort`, and tab.
 */

import type { AccountFacets, AccountQuery, FacetOption } from "../../api/client";
import type { SortState } from "../../components/table";
import type { FilterChip } from "../../components/ui";
import { batchId } from "../../components/batchId.ts";

const TAB_FROZEN_BANNED = "frozen_banned";
const TAB_TWOFA_WAITING = "twofa_waiting";

const regionNames =
  typeof Intl !== "undefined" && typeof Intl.DisplayNames === "function"
    ? new Intl.DisplayNames(["en"], { type: "region" })
    : null;

function regionLabel(iso: string): string {
  const code = iso.toUpperCase();
  if (regionNames) {
    try {
      const name = regionNames.of(code);
      if (name && name !== code) return name;
    } catch {
      // Fall back to ISO code.
    }
  }
  return code;
}

const BLOCKER_SHORT: Record<string, string> = {
  credentials: "no API credentials",
  exit: "exit not working",
  flood: "Telegram wait",
  alive: "not verified yet",
  stale: "check too old",
  other_sessions: "shared",
  twofa: "no cloud password",
  twofa_held: "2FA removing",
  cleared: "clearing first",
  country: "country unresolved",
  buyer: "no buyer now",
};

export const CLIENT_SORT_KEY = "col.sort";
export const CLIENT_FILTER_PREFIX = "col.";

export const SERVER_SORT: Record<string, string> = {
  registered: "register_time",
  phone: "phone",
  availability: "availability",
  health: "liveness",
  verified: "last_verified_at",
  imported: "imported_at",
  sold_when: "sold_at",
  sold_quoted: "sold_quoted",
  sold_price: "sold_price",
  // In the browser until 2026-12-26, over the fifty rows of one page.
  worth: "worth",
  sold_by: "sold_by",
  sold_to: "sold_to",
  sold_paid: "sold_paid",
  sold_window: "sold_window",
};

/** The filters that moved from the browser to the server, and so from `col.<key>` to `<key>`:
 *  an address saved before still means what it said. */
export const ONCE_IN_THE_BROWSER = ["worth", "sold_quoted", "sold_price", "sold_window"] as const;

function listOf(params: URLSearchParams, key: string): string[] {
  const old = (params.get(CLIENT_FILTER_PREFIX + key) ?? "").split(",");
  return [...new Set([...params.getAll(key), ...old].filter(Boolean))];
}

/** URL params that describe chrome/paging/sorting/drawers rather than narrowing rows. */
export const NOT_A_FILTER = new Set([
  "page",
  "sort",
  "size",
  CLIENT_SORT_KEY,
  "run",
  "review",
]);

/** URL params that belong to the filter layer (cleared by "Clear filters" while keeping tab/run/size). */
export const FILTER_PARAM_KEYS = [
  "q",
  "country",
  "ambiguous",
  "liveness",
  "has_2fa",
  "twofa",
  "twofa_wall",
  "stale",
  "proxy_health",
  "proxy_provider",
  "reg_outcome",
  "import",
  "import_id",
  "has_notes",
  "blocker",
  "ready",
  "sold_to",
  "sold_by",
  "sale_status",
  ...ONCE_IN_THE_BROWSER,
  "imported_from",
  "imported_to",
  "registered_from",
  "registered_to",
  "sold_from",
  "sold_until",
] as const;

export type InventoryFilterState = {
  availability: string[];
  disposition: string[];
  undispositioned: boolean;
  twofaWaiting: boolean;
  country: string[];
  liveness: string[];
  twofa: string[];
  stale: "fresh" | "stale" | "";
  proxyHealth: string[];
  proxyProvider: string[];
  regOutcome: string[];
  importIds: string[];
  hasNotes: "yes" | "no" | "";
  blocker: string[];
  soldTo: string[];
  soldBy: string[];
  saleStatus: string[];
  worth: string[];
  soldQuoted: string[];
  soldPrice: string[];
  soldWindow: string[];
  importedFrom: string;
  importedTo: string;
  registeredFrom: string;
  registeredTo: string;
  soldFrom: string;
  soldUntil: string;
  q: string;
};

/** Parse URL search params into a normalised multi-select filter state. */
export function readFilterState(params: URLSearchParams): InventoryFilterState {
  const country = [...new Set(params.getAll("country").map((c) => c.toLowerCase()).filter(Boolean))];
  if (params.get("ambiguous") === "true" && !country.includes("ambiguous")) {
    country.push("ambiguous");
  }

  const twofa = [...new Set(params.getAll("twofa").filter(Boolean))];
  // Backwards compatibility for bookmarked ?has_2fa=true|false and ?twofa_wall=true links.
  if (params.get("has_2fa") === "true" && !twofa.includes("stored") && !twofa.includes("gap")) {
    twofa.push("stored", "gap");
  } else if (params.get("has_2fa") === "false" && !twofa.includes("none")) {
    twofa.push("none");
  }
  if (params.get("twofa_wall") === "true" && !twofa.includes("wall")) {
    twofa.push("wall");
  }

  const blocker = [...new Set(params.getAll("blocker").filter(Boolean))];
  if (params.get("ready") === "true" && !blocker.includes("ready")) {
    blocker.unshift("ready");
  }

  const importIds = [...new Set([...params.getAll("import_id"), ...params.getAll("import")].filter(Boolean))];

  const staleRaw = params.get("stale");
  const stale: "fresh" | "stale" | "" =
    staleRaw === "true" ? "stale" : staleRaw === "false" ? "fresh" : "";

  const notesRaw = params.get("has_notes");
  const hasNotes: "yes" | "no" | "" =
    notesRaw === "true" ? "yes" : notesRaw === "false" ? "no" : "";

  return {
    availability: [...new Set(params.getAll("availability").filter(Boolean))],
    disposition: [...new Set(params.getAll("disposition").filter(Boolean))],
    undispositioned: params.get("undispositioned") === "true",
    twofaWaiting: params.get(TAB_TWOFA_WAITING) === "true",
    country,
    liveness: [...new Set(params.getAll("liveness").filter(Boolean))],
    twofa,
    stale,
    proxyHealth: [...new Set(params.getAll("proxy_health").filter(Boolean))],
    proxyProvider: [...new Set(params.getAll("proxy_provider").filter(Boolean))],
    regOutcome: [...new Set(params.getAll("reg_outcome").filter(Boolean))],
    importIds,
    hasNotes,
    blocker,
    soldTo: [...new Set(params.getAll("sold_to").filter(Boolean))],
    soldBy: [...new Set(params.getAll("sold_by").filter(Boolean))],
    saleStatus: [...new Set(params.getAll("sale_status").filter(Boolean))],
    worth: listOf(params, "worth"),
    soldQuoted: listOf(params, "sold_quoted"),
    soldPrice: listOf(params, "sold_price"),
    soldWindow: listOf(params, "sold_window"),
    importedFrom: params.get("imported_from") ?? "",
    importedTo: params.get("imported_to") ?? "",
    registeredFrom: params.get("registered_from") ?? "",
    registeredTo: params.get("registered_to") ?? "",
    soldFrom: params.get("sold_from") ?? "",
    soldUntil: params.get("sold_until") ?? "",
    q: params.get("q") ?? "",
  };
}

const PLAIN_DAY = /^(\d{4})-(\d{2})-(\d{2})$/;

/** A day as a date field writes it, `2026-12-26`, on this PC's calendar. */
function dayOf(at: Date): string {
  const two = (part: number) => String(part).padStart(2, "0");
  return `${at.getFullYear()}-${two(at.getMonth() + 1)}-${two(at.getDate())}`;
}

/**
 * The first or the last moment of a day on this PC's calendar, as the server compares it.
 *
 * The server reads a plain `2026-12-26` as a day in UTC, and every date the table draws is a
 * day here. In Dhaka the two are six hours apart, so a delivery taken in at 05:16 on the 26th
 * read *Dec 26* in its column and was missing from *Imported from 2026-12-26* (2026-12-26).
 * The address keeps the plain day, which is what the date fields and the chips show; only the
 * request carries the moment. What is not a plain day goes as it was written: a moment is
 * already exact, and a day no calendar has is the server's to refuse in words.
 */
function edgeOfDay(written: string, edge: "start" | "end"): string | undefined {
  const parts = PLAIN_DAY.exec(written);
  if (!parts) return written || undefined;
  const [year, month, day] = [Number(parts[1]), Number(parts[2]) - 1, Number(parts[3])];
  const start = new Date(year, month, day);
  if (dayOf(start) !== written) return written;
  return (edge === "start" ? start : new Date(year, month, day, 23, 59, 59, 999)).toISOString();
}

/** Build the server `AccountQuery` from URL search params. */
export function buildAccountQuery(
  params: URLSearchParams,
  opts: { page: number; pageSize: number; defaultSort: string },
): AccountQuery {
  const state = readFilterState(params);
  const sorted = resolveSort(params, opts.defaultSort);
  const sortKey = sorted ? SERVER_SORT[sorted.key] : undefined;
  const sortParam =
    params.get("sort") ?? (sorted && sortKey ? (sorted.dir === "desc" ? "-" : "") + sortKey : opts.defaultSort);

  const realCountries = state.country.filter((c) => c !== "ambiguous");
  const wantAmbiguous = state.country.includes("ambiguous");

  const numericImports = state.importIds
    .map((v) => Number(v))
    .filter((n) => Number.isFinite(n) && n > 0);

  // Preserve exact `ready=true` when it's the only readiness selector, or pass `blocker[]`.
  const onlyReady =
    state.blocker.length === 1 && state.blocker[0] === "ready" && params.get("ready") === "true";

  return {
    availability: state.availability.length ? state.availability : undefined,
    disposition: state.disposition.length ? state.disposition : undefined,
    undispositioned: state.undispositioned ? true : undefined,
    twofa_waiting: state.twofaWaiting ? true : undefined,
    country: state.country.length ? (wantAmbiguous && realCountries.length ? state.country : realCountries.length ? realCountries : undefined) : undefined,
    country_ambiguous: wantAmbiguous && realCountries.length === 0 ? true : undefined,
    liveness: state.liveness.length ? state.liveness : undefined,
    twofa: state.twofa.length ? state.twofa : undefined,
    stale: state.stale === "stale" ? true : state.stale === "fresh" ? false : undefined,
    proxy_health: state.proxyHealth.length ? state.proxyHealth : undefined,
    proxy_provider: state.proxyProvider.length ? state.proxyProvider : undefined,
    reg_outcome: state.regOutcome.length ? state.regOutcome : undefined,
    import_ids: numericImports.length ? numericImports : undefined,
    has_notes: state.hasNotes === "yes" ? true : state.hasNotes === "no" ? false : undefined,
    ready: onlyReady ? true : undefined,
    blocker: !onlyReady && state.blocker.length ? state.blocker : undefined,
    sold_to: state.soldTo.length ? state.soldTo : undefined,
    sold_by: state.soldBy.length ? state.soldBy : undefined,
    sale_status: state.saleStatus.length ? state.saleStatus : undefined,
    worth: state.worth.length ? state.worth : undefined,
    sold_quoted: state.soldQuoted.length ? state.soldQuoted : undefined,
    sold_price: state.soldPrice.length ? state.soldPrice : undefined,
    sold_window: state.soldWindow.length ? state.soldWindow : undefined,
    imported_from: edgeOfDay(state.importedFrom, "start"),
    imported_to: edgeOfDay(state.importedTo, "end"),
    registered_from: edgeOfDay(state.registeredFrom, "start"),
    registered_to: edgeOfDay(state.registeredTo, "end"),
    sold_from: edgeOfDay(state.soldFrom, "start"),
    sold_until: edgeOfDay(state.soldUntil, "end"),
    q: state.q.trim() || undefined,
    page: opts.page,
    page_size: opts.pageSize,
    sort: sortParam,
  };
}

/** Resolve the table's active sort state, letting explicit `col.sort` win over the default server sort. */
export function resolveSort(params: URLSearchParams, defaultSort: string): SortState {
  const client = params.get(CLIENT_SORT_KEY) ?? "";
  const explicitServer = params.get("sort");
  if (client && !explicitServer) {
    return { key: client.replace(/^-/, ""), dir: client.startsWith("-") ? "desc" : "asc" };
  }
  const effective = explicitServer ?? defaultSort;
  if (effective) {
    const desc = effective.startsWith("-");
    const server = effective.replace(/^-/, "");
    const key = Object.entries(SERVER_SORT).find(([, value]) => value === server)?.[0];
    if (key) return { key, dir: desc ? "desc" : "asc" };
  }
  return null;
}

/**
 * Write a new sort state to URL params cleanly.
 *
 * A heading goes *up, down, not sorted*, and *not sorted* means the tab's own order. On the
 * heading that is the tab's own order the third step led back to the second, so a click on
 * *Imported* or *Sold* did nothing (2026-12-26). There it goes up and down only.
 */
export function applySort(params: URLSearchParams, next: SortState, defaultSort = ""): URLSearchParams {
  const search = new URLSearchParams(params);
  const own = resolveSort(new URLSearchParams(), defaultSort);
  const now = resolveSort(params, defaultSort);
  if (!next && own && now && now.key === own.key && now.dir === own.dir) {
    next = { key: own.key, dir: own.dir === "desc" ? "asc" : "desc" };
  }
  search.delete("page");
  search.delete("sort");
  search.delete(CLIENT_SORT_KEY);
  if (next) {
    const prefix = next.dir === "desc" ? "-" : "";
    if (SERVER_SORT[next.key]) search.set("sort", prefix + SERVER_SORT[next.key]);
    else search.set(CLIENT_SORT_KEY, prefix + next.key);
  }
  return search;
}

/** Set a repeatable multi-select param in the URL (resets `page`). */
export function setMultiParam(
  params: URLSearchParams,
  key: string,
  values: string[],
  alsoDelete: string[] = [],
): URLSearchParams {
  const next = new URLSearchParams(params);
  next.delete("page");
  next.delete(key);
  for (const extra of alsoDelete) next.delete(extra);
  for (const v of [...new Set(values.filter(Boolean))]) {
    next.append(key, v);
  }
  return next;
}

/** Apply multi-select states (combining availabilities + dispositions cleanly). */
export function applyMultiStates(
  params: URLSearchParams,
  selected: string[],
): URLSearchParams {
  const next = new URLSearchParams(params);
  next.delete("page");
  next.delete("availability");
  next.delete("disposition");
  next.delete("undispositioned");
  next.delete(TAB_TWOFA_WAITING);
  next.delete("ready");

  const avail = new Set<string>();
  const disp = new Set<string>();
  for (const item of selected) {
    if (item === TAB_TWOFA_WAITING) {
      next.set(TAB_TWOFA_WAITING, "true");
    } else if (item === TAB_FROZEN_BANNED) {
      disp.add("frozen");
      disp.add("banned");
    } else if (item.startsWith("disp_")) {
      disp.add(item.slice(5));
    } else if (item === "set_aside") {
      avail.add("quarantined");
      next.set("undispositioned", "true");
    } else if (item) {
      avail.add(item);
    }
  }
  for (const a of avail) next.append("availability", a);
  for (const d of disp) next.append("disposition", d);
  return next;
}

/** Clear all active filters while preserving `run` (open console), `size`, `sort`, and optionally the tab. */
export function clearFilters(
  params: URLSearchParams,
  opts: { keepTab?: boolean } = { keepTab: true },
): URLSearchParams {
  const next = new URLSearchParams(params);
  next.delete("page");
  for (const key of FILTER_PARAM_KEYS) next.delete(key);
  for (const key of [...next.keys()]) {
    if (key.startsWith(CLIENT_FILTER_PREFIX) && key !== CLIENT_SORT_KEY) next.delete(key);
  }
  if (!opts.keepTab) {
    next.delete("availability");
    next.delete("disposition");
    next.delete("undispositioned");
    next.delete(TAB_TWOFA_WAITING);
    next.delete("ready");
  }
  return next;
}

/** Count how many distinct filter controls are currently narrowing the table (excluding the tab). */
export function activeFilterCount(params: URLSearchParams): number {
  const state = readFilterState(params);
  let count = 0;
  if (state.country.length) count += 1;
  if (state.liveness.length) count += 1;
  if (state.twofa.length) count += 1;
  if (state.stale) count += 1;
  if (state.proxyHealth.length) count += 1;
  if (state.proxyProvider.length) count += 1;
  if (state.regOutcome.length) count += 1;
  if (state.importIds.length) count += 1;
  if (state.hasNotes) count += 1;
  if (state.blocker.length) count += 1;
  if (state.soldTo.length) count += 1;
  if (state.soldBy.length) count += 1;
  if (state.saleStatus.length) count += 1;
  if (state.worth.length) count += 1;
  if (state.soldQuoted.length) count += 1;
  if (state.soldPrice.length) count += 1;
  if (state.soldWindow.length) count += 1;
  if (state.importedFrom || state.importedTo) count += 1;
  if (state.registeredFrom || state.registeredTo) count += 1;
  if (state.soldFrom || state.soldUntil) count += 1;
  const counted = new Set<string>(ONCE_IN_THE_BROWSER.map((key) => CLIENT_FILTER_PREFIX + key));
  for (const [key, value] of params.entries()) {
    if (key.startsWith(CLIENT_FILTER_PREFIX) && key !== CLIENT_SORT_KEY && !counted.has(key) && value) count += 1;
  }
  return count;
}

/** Format a multi-select value list compactly for a chip (`A, B` or `A, B +3`). */
export function compactList(labels: string[]): string {
  if (labels.length <= 2) return labels.join(", ");
  return `${labels.slice(0, 2).join(", ")} +${labels.length - 2}`;
}

const LIVENESS_LABEL: Record<string, string> = {
  alive: "Alive",
  unknown: "Unchecked",
  dead: "Dead",
  banned: "Banned",
};
const TWOFA_LABEL: Record<string, string> = {
  none: "No 2FA",
  stored: "Password held",
  gap: "Missing password",
  wall: "Never signed in",
};
const PROXY_HEALTH_LABEL: Record<string, string> = {
  ok: "Up",
  degraded: "Degraded",
  dead: "Down",
  unknown: "Unchecked",
  none: "No proxy",
};
const PROXY_PROVIDER_LABEL: Record<string, string> = {
  nodemaven: "NodeMaven",
  kookeey: "Kookeey",
  other: "Custom",
  none: "No proxy",
};
const REG_OUTCOME_LABEL: Record<string, string> = {
  registered: "Fresh signup",
  adopted: "Adopted",
  "2fa": "2FA",
  "2fa_workable": "2FA workable",
  unknown: "Unknown",
};
const SALE_STATUS_LABEL: Record<string, string> = {
  verified: "Verified",
  waiting: "Pending",
  refused: "Refused",
  blocked: "Blocked",
};

/** The words of the price and window menus, for a chip whose menu has no such row any more. */
export const VALUE_LABEL: Record<string, string> = {
  tier_high: "High value ($1.50+)",
  tier_mid: "Standard ($0.80 – $1.49)",
  tier_low: "Budget (< $0.80)",
  tier_unpriced: "No live quote",
  tier_stale: "Stale price (> 6h)",
  high: "$1.50+",
  mid: "$0.80 – $1.49",
  low: "< $0.80",
  unquoted: "No quote stated",
  unpriced: "Unstated / pending",
  underquote: "Paid under quote",
  open: "Inside window",
  overdue: "Window expired",
  closed: "Window closed",
  nowindow: "No window set",
};

const STATE_LABEL: Record<string, string> = {
  sellable: "Active",
  unverified: "Unverified",
  held: "Held",
  offered: "Offered",
  sold: "Sold",
  locked_2fa: "2FA Waiting",
  quarantined: "Set aside",
  frozen: "Frozen",
  banned: "Banned",
  dead: "Dead",
  deleted: "Deleted",
  waiting: "Waiting",
  duplicate: "Duplicate",
};

function combinedStateLabels(state: InventoryFilterState): string[] {
  const labels: string[] = [];
  for (const a of state.availability) {
    if (a === "quarantined" && state.undispositioned) labels.push("Set aside");
    else if (a === "locked_2fa" && state.twofaWaiting) continue;
    else labels.push(STATE_LABEL[a] ?? a);
  }
  if (state.twofaWaiting) labels.push("2FA Waiting");

  const mergedFrozenBanned =
    state.disposition.length === 2 &&
    state.disposition.includes("frozen") &&
    state.disposition.includes("banned") &&
    labels.length === 0;
  if (!mergedFrozenBanned) {
    for (const d of state.disposition) labels.push(STATE_LABEL[d] ?? d);
  }
  return labels.length > 1 ? labels : [];
}

/** Unified active filter chips — one per server axis, zero duplicates. */
export function buildServerFilterChips(
  params: URLSearchParams,
  facets: AccountFacets | undefined,
  onUpdate: (next: URLSearchParams) => void,
): FilterChip[] {
  const state = readFilterState(params);
  const chips: FilterChip[] = [];

  const multiStateLabels = combinedStateLabels(state);
  if (multiStateLabels.length > 1) {
    chips.push({
      key: "states",
      label: "States",
      value: compactList(multiStateLabels),
      onRemove: () => onUpdate(applyMultiStates(params, [])),
    });
  }

  if (state.country.length) {
    const names = state.country.map((c) => (c === "ambiguous" ? "No country" : regionLabel(c)));
    chips.push({
      key: "country",
      label: "Country",
      value: compactList(names),
      onRemove: () => onUpdate(setMultiParam(params, "country", [], ["ambiguous"])),
    });
  }
  if (state.blocker.length) {
    const names = state.blocker.map((b) =>
      b === "ready" ? "Ready now" : BLOCKER_SHORT[b] ?? b.replace(/_/g, " "),
    );
    chips.push({
      key: "blocker",
      label: "Readiness",
      value: compactList(names),
      onRemove: () => onUpdate(setMultiParam(params, "blocker", [], ["ready"])),
    });
  }
  if (state.liveness.length) {
    chips.push({
      key: "liveness",
      label: "Liveness",
      value: compactList(state.liveness.map((v) => LIVENESS_LABEL[v] ?? v)),
      onRemove: () => onUpdate(setMultiParam(params, "liveness", [])),
    });
  }
  if (state.twofa.length) {
    chips.push({
      key: "twofa",
      label: "2FA",
      value: compactList(state.twofa.map((v) => TWOFA_LABEL[v] ?? v)),
      onRemove: () => onUpdate(setMultiParam(params, "twofa", [], ["has_2fa", "twofa_wall"])),
    });
  }
  if (state.stale) {
    chips.push({
      key: "stale",
      label: "Check",
      value: state.stale === "stale" ? "Stale" : "Fresh",
      onRemove: () => {
        const next = new URLSearchParams(params);
        next.delete("stale");
        next.delete("page");
        onUpdate(next);
      },
    });
  }
  if (state.proxyHealth.length) {
    chips.push({
      key: "proxy_health",
      label: "Proxy",
      value: compactList(state.proxyHealth.map((v) => PROXY_HEALTH_LABEL[v] ?? v)),
      onRemove: () => onUpdate(setMultiParam(params, "proxy_health", [])),
    });
  }
  if (state.proxyProvider.length) {
    chips.push({
      key: "proxy_provider",
      label: "Provider",
      value: compactList(state.proxyProvider.map((v) => PROXY_PROVIDER_LABEL[v] ?? v)),
      onRemove: () => onUpdate(setMultiParam(params, "proxy_provider", [])),
    });
  }
  if (state.regOutcome.length) {
    chips.push({
      key: "reg_outcome",
      label: "Outcome",
      value: compactList(state.regOutcome.map((v) => REG_OUTCOME_LABEL[v] ?? v)),
      onRemove: () => onUpdate(setMultiParam(params, "reg_outcome", [])),
    });
  }
  if (state.importIds.length) {
    chips.push({
      key: "import_id",
      label: "Batch",
      value: compactList(state.importIds.map((id) => batchId(id))),
      onRemove: () => onUpdate(setMultiParam(params, "import_id", [], ["import"])),
    });
  }
  if (state.hasNotes) {
    chips.push({
      key: "has_notes",
      label: "Notes",
      value: state.hasNotes === "yes" ? "Has note" : "No note",
      onRemove: () => {
        const next = new URLSearchParams(params);
        next.delete("has_notes");
        next.delete("page");
        onUpdate(next);
      },
    });
  }
  if (state.soldTo.length) {
    const labelMap = new Map((facets?.sold_to ?? []).map((o) => [o.value, o.label]));
    chips.push({
      key: "sold_to",
      label: "Buyer",
      value: compactList(state.soldTo.map((k) => labelMap.get(k) ?? k)),
      onRemove: () => onUpdate(setMultiParam(params, "sold_to", [])),
    });
  }
  if (state.soldBy.length) {
    chips.push({
      key: "sold_by",
      label: "Seller",
      value: compactList(state.soldBy),
      onRemove: () => onUpdate(setMultiParam(params, "sold_by", [])),
    });
  }
  if (state.saleStatus.length) {
    chips.push({
      key: "sale_status",
      label: "Payment",
      value: compactList(state.saleStatus.map((v) => SALE_STATUS_LABEL[v] ?? v)),
      onRemove: () => onUpdate(setMultiParam(params, "sale_status", [])),
    });
  }
  const fromMenu = (key: string, label: string, values: string[], menu: FacetOption[] | undefined) => {
    if (!values.length) return;
    const words = new Map((menu ?? []).map((option) => [option.value, option.label]));
    chips.push({
      key,
      label,
      value: compactList(values.map((value) => words.get(value) ?? VALUE_LABEL[value] ?? value)),
      onRemove: () => onUpdate(setMultiParam(params, key, [], [CLIENT_FILTER_PREFIX + key])),
    });
  };
  fromMenu("worth", "Worth", state.worth, facets?.worth);
  fromMenu("sold_quoted", "Quoted", state.soldQuoted, facets?.sold_quoted);
  fromMenu("sold_price", "Paid", state.soldPrice, facets?.sold_price);
  fromMenu("sold_window", "Window", state.soldWindow, facets?.sold_window);
  const addRangeChip = (key: string, label: string, from: string, to: string, fk: string, tk: string) => {
    if (!from && !to) return;
    const text = from && to ? `${from} → ${to}` : from ? `from ${from}` : `until ${to}`;
    chips.push({
      key,
      label,
      value: text,
      onRemove: () => {
        const next = new URLSearchParams(params);
        next.delete(fk);
        next.delete(tk);
        next.delete("page");
        onUpdate(next);
      },
    });
  };
  addRangeChip("imported_range", "Imported", state.importedFrom, state.importedTo, "imported_from", "imported_to");
  addRangeChip("registered_range", "Registered", state.registeredFrom, state.registeredTo, "registered_from", "registered_to");
  addRangeChip("sold_range", "Sold", state.soldFrom, state.soldUntil, "sold_from", "sold_until");

  return chips;
}

/* ---- Built-in quick presets & localStorage saved views -------------------- */

export type FilterPreset = {
  id: string;
  name: string;
  description: string;
  build: (now?: Date) => URLSearchParams;
};

/** The day that many days back on this PC's calendar: *Today*, *3d*, *7d*, *30d* and the
 *  *Imported today* view. Counted in days and not in hours, so a night the clocks change is
 *  still one night. */
export function daysAgo(days: number, now = new Date()): string {
  return dayOf(new Date(now.getFullYear(), now.getMonth(), now.getDate() - days));
}

export const BUILTIN_PRESETS: FilterPreset[] = [
  {
    id: "ready-now",
    name: "Ready to sell now",
    description: "Active accounts passing every readiness check",
    build: () => {
      const p = new URLSearchParams();
      p.append("availability", "sellable");
      p.append("blocker", "ready");
      return p;
    },
  },
  {
    id: "needs-2fa",
    name: "Cloud password standing",
    description: "Held passwords being removed or missing passwords awaiting reset",
    build: () => {
      const p = new URLSearchParams();
      p.append("twofa", "stored");
      p.append("twofa", "gap");
      return p;
    },
  },
  {
    id: "proxy-issues",
    name: "Exit proxy issues",
    description: "Active accounts whose exit is down, degraded, unchecked, or missing",
    build: () => {
      const p = new URLSearchParams();
      p.append("availability", "sellable");
      for (const h of ["dead", "degraded", "unknown", "none"]) p.append("proxy_health", h);
      return p;
    },
  },
  {
    id: "stale-stock",
    name: "Stale checks",
    description: "Active accounts needing a fresh Telegram verification",
    build: () => {
      const p = new URLSearchParams();
      p.append("availability", "sellable");
      p.set("stale", "true");
      return p;
    },
  },
  {
    id: "arrived-today",
    name: "Imported today",
    description: "Accounts taken in since midnight",
    build: (now) => {
      const p = new URLSearchParams();
      p.set("imported_from", daysAgo(0, now));
      return p;
    },
  },
  {
    id: "sold-pending",
    name: "Sold · pending payout",
    description: "Sold accounts still waiting for buyer confirmation or blocked",
    build: () => {
      const p = new URLSearchParams();
      p.append("availability", "sold");
      p.append("sale_status", "waiting");
      p.append("sale_status", "blocked");
      return p;
    },
  },
];

export type SavedView = {
  id: string;
  name: string;
  query: string;
};

const SAVED_VIEWS_KEY = "saba.inventory.savedViews.v1";

export function loadSavedViews(): SavedView[] {
  try {
    const raw = localStorage.getItem(SAVED_VIEWS_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed)
      ? parsed.filter((v) => v && typeof v.id === "string" && typeof v.name === "string" && typeof v.query === "string")
      : [];
  } catch {
    return [];
  }
}

export function saveViews(views: SavedView[]): void {
  try {
    localStorage.setItem(SAVED_VIEWS_KEY, JSON.stringify(views));
  } catch {
    // Ignore quota errors cleanly.
  }
}
