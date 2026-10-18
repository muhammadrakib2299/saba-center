/**
 * Inventory — the working surface.
 *
 * Filters live in the URL, so a view survives a reload and can be pasted to someone else.
 * Everything is server-paged; the client only renders. The table's filters are therefore
 * wired to the server rather than filtering the fifty rows that happen to be on screen —
 * filtering one page is not filtering.
 *
 * Two columns are computed here rather than stored: **worth** and **best buyer**. An
 * account's value is its country's best live price, and that changes hourly, so it belongs
 * beside the row rather than in it.
 *
 * The actions column is for the operator who sells one account by hand: copy the number,
 * read the login code, record the sale. Everything else — verify, hold, release — is a
 * click away in the same place.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";

import { api, type AccountQuery, type AccountSummary, type BulkActionKind } from "../../api/client";
import { MiniStack } from "../../components/charts";
import { countryName } from "../../components/countries";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { BLOCKER_LABEL, BLOCKER_SENTENCE } from "../../components/readiness";
import {
  DataTable,
  PageStepper,
  type Column,
  type SortState,
} from "../../components/table";
import { useToast } from "../../components/toast";
import {
  AVAILABILITY_TONE,
  Banner,
  Button,
  ConfirmDialog,
  CopyButton,
  Dropdown,
  EmptyState,
  Flag,
  IconButton,
  IdentityCell,
  MenuDivider,
  MenuItem,
  MenuLabel,
  Page,
  PageFill,
  PageHeader,
  Panel,
  PhoneCell,
  Pill,
  RelativeTime,
  cx,
  money,
  plural,
  problemOf,
  useTicker,
  type FilterChip,
  type SegmentTone,
  type Tone,
} from "../../components/ui";
import {
  NotStated,
  SaidCell,
  VerifiedPill,
  WhenCell,
  Window,
  saidWord,
  sourceWord,
  underQuote,
  verifiedWord,
  windowSort,
  type SaleLike,
} from "../../components/sale";
import { readNote, type NoteLine, type NoteTone } from "../../components/notes";
import { ChangeExitDialog, ClearAllDialog } from "./AccountActions";
import { AccountDrawer } from "./AccountDrawer";
import { FATE_OPTIONS, ManualSellDrawer } from "./ManualSell";
import { LIVE_RUN_STATES, RunConsole } from "./RunConsole";

import { SellSelectionModal } from "./SellSelection";
import { UnreachableReview } from "./UnreachableReview";
import { Tooltip } from "../../components/tooltip";
import {
  inventoryAccountsQueryKey,
  inventorySnapshotState,
  runIfInventoryActionable,
} from "./inventorySnapshot.js";

/** Why an action over the ticked rows is greyed: the snapshot is not one to act on yet. */
const SNAPSHOT_PAUSED = "Paused until this view's rows and counts have loaded and agree.";

/** The sale on a sold row, as both screens read it (D66). */
function saleOf(row: AccountSummary): SaleLike {
  return {
    sold_at: row.sold_at ?? "",
    verified_at: row.sold_verified_at,
    rejected_at: row.sold_rejected_at,
    blocked_at: row.sold_blocked_at,
    verification_deadline_at: row.sold_deadline_at,
    price_cents: row.sold_price_cents ?? 0,
    quoted_price_cents: row.sold_quoted_cents,
    unpriced: row.sold_unpriced,
  };
}

/** On the Sold view the number's mark answers the Sales page's question — is the money
 *  confirmed — rather than repeating the tab the row was found under. */
function soldTone(row: AccountSummary): "good" | "bad" | "warn" | "info" {
  if (!row.sold_at) return "info";
  return row.sold_verified_at ? "good" : row.sold_rejected_at ? "bad" : "warn";
}
/** The fates a hand-sale that did not sell can record. Each is a `quarantined` account with
 *  a `disposition`, so its tab filters on `disposition`, not `availability`. */
const FATES = ["banned", "frozen", "dead", "deleted", "waiting", "duplicate"] as const;
/** The fates that get a tab of their own.
 *
 *  `waiting` is missing on purpose, and is still very much a fate: it rides in the **2FA
 *  Waiting** tab instead, beside the `locked_2fa` accounts it is the way out of (**D59**).
 *  It stays in `FATES` above because that list is what `setAsideGeneric` subtracts to find
 *  quarantine with no fate at all — drop it there and every waiting account would be counted
 *  a second time under *Set aside*. */
const FATE_TABS = FATES.filter((fate) => fate !== "waiting");
/** What a tab's count is drawn in (§269): the colour of the Status stamp on the rows it counts,
 *  from the one map the stamps are drawn from. The counts had a map of their own, and on five
 *  tabs a count and its stamps disagreed — *Deleted* red over grey stamps, *Set aside* grey
 *  over red, *Held* and *Offered* violet over amber and blue, *2FA Waiting* amber over grey (§271). */
const stampTone = (state: string): SegmentTone => AVAILABILITY_TONE[state] ?? "neutral";
/** The one tab that is neither an availability nor a disposition but an `or` over both. */
const TWOFA_WAITING = "twofa_waiting";
const FATE_LABEL: Record<string, string> = {
  banned: "Banned",
  frozen: "Frozen",
  dead: "Dead",
  deleted: "Deleted",
  // Kept although `FATE_TABS` never asks for it: `waiting` is still a fate everywhere else,
  // and a label that vanishes with its tab is a trap for whoever restores one.
  waiting: "Waiting",
  duplicate: "Duplicate",
};
/** What a finished bulk action is called in the toast that reports it. A fate is not here:
 *  its own name is the sentence (*moved to frozen*), which is the fallback. */
const VERB: Record<string, string> = {
  hold: "held",
  release: "released",
  quarantine: "set aside",
  verify: "queued for verification",
  refresh_exit: "queued for a fresh exit",
  end_sessions: "queued to sign their other devices out",
  reset_2fa: "queued 7-day 2FA reset",
  recover_frozen: "cleared frozen disposition & queued verification",
};

/** The line under it, for the actions that only *start* something. Nothing where the verb
 *  already says the whole of it — a hint that repeats the headline is noise. */
const HINT: Record<string, string> = {
  refresh_exit:
    "Each gets a new exit IP in its own country, then is re-verified — a working one becomes sellable on its own.",
  end_sessions:
    "Ours keeps working. Each account's list is re-read once the worker has been through it.",
  reset_2fa:
    "Telegram enforces a mandatory 7-day waiting period. Background sweep finalizes reset upon expiry.",
  recover_frozen:
    "Frozen restriction cleared. Accounts are re-verified; alive sessions return directly to Active Stock.",
};

/** The actions that hand work to the worker rather than finishing in the request. The page
 *  polls fast for a minute and a half afterwards, so the verdict lands on its own. */
const QUEUES_WORK = new Set(["verify", "refresh_exit", "end_sessions", "reset_2fa", "recover_frozen"]);

/** The date this row becomes stock again, when it is only waiting for a clock to run out.
 *
 *  The column's rule is that readiness is a question about stock that could go out today, so
 *  a quarantined row is not asked it and draws a dash. An account parked in *2FA Waiting* is
 *  the one exception worth making: it is not set aside, it is **mid-workflow** — the reset is
 *  running, Telegram named the date, and the hourly sweep puts it back on its own. Asked what
 *  the column should say about those, the operator asked for the one fact a dash withholds:
 *  *when*.
 *
 *  Keyed on `waiting_until` rather than on the disposition, so a row filed as dead or frozen
 *  keeps its dash — those are not coming back, and a countdown would promise that they are. */
function waitingOn(row: AccountSummary): string | null {
  return row.availability !== "sold" && row.waiting_until ? row.waiting_until : null;
}

/** A deadline as the two largest units that still fit a 132px cell — `2d 4h`, `6h 12m`, `8m`.
 *
 *  Not `spanOf` in `components/ui`, which answers a different question. That one rounds to a
 *  single unit because it measures *age*, where "2d" and "2d 4h" carry the same meaning and
 *  the second half is noise. A countdown is read to decide whether to wait, and the hour
 *  inside the day is the half that decides it — "2d" against "2d 23h" is a working day apart.
 *
 *  The page's own 60-second ticker re-renders this, so it counts down on screen rather than
 *  going stale between reloads. */
function countdown(value: string): string {
  const minutes = Math.floor((new Date(value).getTime() - Date.now()) / 60_000);
  if (minutes <= 0) return "due now";
  const days = Math.floor(minutes / 1440);
  const hours = Math.floor((minutes % 1440) / 60);
  if (days) return hours ? `${days}d ${hours}h` : `${days}d`;
  return hours ? `${hours}h ${minutes % 60}m` : `${minutes}m`;
}

const DEFAULT_PAGE_SIZE = 50;

/** How wide the *Note* column is, in one place: the column sets it, and the cell caps itself
 *  at it so a single long note cannot widen the column for every row beside it. */
const NOTE_WIDTH = 220;

/** Server sort keys, and the table columns that map to them. */
/** Columns the **API** orders, and the `?sort=` each becomes.
 *
 *  Every column carrying one is marked `serverSort` so the table leaves its order alone. A
 *  column outside this map is ordered in the browser, by its own `sortValue` — which is what
 *  *Worth* needs, and never had, because a key the server did not recognise used to be
 *  answered by clearing the sort entirely. */
const SERVER_SORT: Record<string, string> = {
  phone: "phone",
  country: "country_iso",
  availability: "availability",
  verified: "last_verified_at",
  // Two dates, two columns, two orders (§213). They were one key sorting on the import,
  // which meant the heading said *Registered* first and the arrow ordered by the other one.
  registered: "register_time",
  imported: "imported_at",
  sold_when: "sold_at",
};

/** Where a sort the **server** does not know rides instead — `col.sort`, beside the `col.<key>`
 *  a client-side filter uses. Module scope because the tab switch clears it too, well above
 *  where the table reads it. */
const CLIENT_SORT_KEY = "col.sort";

/** One buyer's offer for a country. */
type Offer = { cents: number; buyer: string; name: string };

/** What a country is worth, and to whom — including the parts a single winner cannot say.
 *
 *  `tied` is every buyer paying the top price (one entry when nobody ties), so a free choice
 *  reads as a free choice. `runnersUp` is the same list one price down — what the country is
 *  still worth if the winner fills up, and *who* would pay it.
 *
 *  Both are lists for the same reason. A tie is not a detail: when three buyers pay $1.00 for
 *  Germany, naming whichever one the price list yielded first prints a decision that was never
 *  made. That is as true of the second price as of the first, and `runnerUp` used to be a
 *  single offer — so a second place shared by two buyers showed one of them and hid the other. */
type BestPrice = Offer & { tied: Offer[]; runnersUp: Offer[] };

export function InventoryPage() {
  useTicker(60_000);

  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [openPhone, setOpenPhone] = useState<string | null>(null);
  /* The two console actions that open a dialog of their own. The other two — sign the other
     devices out, and the sale's sign-out — are a mutation and the hand-sale drawer, both of
     which the page already has.

     Held as a list of numbers, not as a row: the row's `…` menu opens each of these for one
     account and the selection bar opens the same dialog for everything ticked, and one shape
     that covers both is what keeps the two from becoming two dialogs that drift. A single
     phone still names itself in the title. */
  const [changingExit, setChangingExit] = useState<string[] | null>(null);
  const [clearingAll, setClearingAll] = useState<string[] | null>(null);
  const [selling, setSelling] = useState<AccountSummary | null>(null);
  /** The sold account whose sign-out never completed, waiting on a confirmation. */
  const [signingOut, setSigningOut] = useState<AccountSummary | null>(null);
  /** The same, over a ticked set: every selected sale whose credential is still live. One
   *  confirmation for all of them, and a typed phrase on it — twelve one-way doors on one
   *  click is exactly the click a plain yes/no does not deserve. */
  const [signingOutMany, setSigningOutMany] = useState<AccountSummary[] | null>(null);
  /** Runs the operator put away without closing. They keep running either way — what this
   *  buys is the page underneath, and a way back that is not a menu. */
  const [minimized, setMinimized] = useState<number[]>([]);
  /* There was a `confirm` state here, and a dialog for it at the foot of this file, and
     nothing ever set it to anything but `null` — so the dialog could not open and the
     selection bar had always acted immediately. Removed rather than wired up, for two
     reasons. It was never finished: its confirm button read *"Release them"* for the
     quarantine case and its body had no branch for one at all, so making it appear would
     have meant inventing the behaviour, not restoring it. And every action it stood in front
     of — Hold back, Put back to sellable, the four fates — is reversible in one click, while
     the two that are not, *Clear all data* and *Sign out*, have their own dialogs and their
     own typed phrases. A guard that does not run is worse than no guard: it tells the next
     reader there is one. (2026-09-10) */
  /** The numbers the operator ticked, once they have asked to sell them. */
  const [sellingBatch, setSellingBatch] = useState<string[] | null>(null);
  /** When a run was asked for. `POST /sell/runs` answers with the *task*; the run row is
   *  created by the worker when it claims it, so the id has to be discovered rather than
   *  returned. */
  const [watchSince, setWatchSince] = useState<number | null>(null);
  /** The run the console is watching lives in the URL (`?run=`), so a reload mid-run — or a
   *  console closed too soon — comes straight back to it while the run is still going
   *  run by id. It used to be component state, which is how a run in flight could be lost. */
  const consoleRunId = params.get("run") ? Number(params.get("run")) : null;
  const openConsole = (id: number | null) => {
    const next = new URLSearchParams(params);
    if (id === null) next.delete("run");
    else next.set("run", String(id));
    setParams(next, { replace: true });
  };
  /** Until when to poll quickly. Verifying and bulk actions only *queue* work — the verdict
   *  lands seconds later, from the worker, and at the resting 20s cadence the operator
   *  watches a row they just acted on sit unchanged for most of a minute. */
  const [busyUntil, setBusyUntil] = useState(0);
  const queryClient = useQueryClient();
  const toast = useToast();

  const page = Number(params.get("page") ?? 1);
  const pageSize = Number(params.get("size") ?? DEFAULT_PAGE_SIZE);

  const activeAvailability = params.getAll("availability");
  /** The Sold tab answers a different question from every other one.
   *
   *  *Ready*, *Health* and *Worth* are about stock that might sell: whether it can go out
   *  today, whether it still signs in, what a buyer would pay for it. None of that means
   *  anything about a number that has already gone, and on this tab all three were still
   *  drawn — three columns of "—" where the buyer, the price and the money should have been.
   *
   *  It is ordered differently too, below. */
  const viewingSold = activeAvailability.length === 1 && activeAvailability[0] === "sold";

  /* Sold opens on the newest sale; every other tab opens on the newest import.
   *
   *  The other tabs are stock waiting to go, and *when did this arrive* is the right first
   *  screen for them. Sold is a ledger — it is opened to see what has just left — and under
   *  `-imported_at` a sale made a minute ago sat wherever its *import* date happened to put
   *  it, which on this installation is third and fourth down the page, beneath numbers sold
   *  two days earlier. Two dates, and the tab was sorting by the one it does not ask about.
   *
   *  Only the default moves. A `?sort=` already in the URL still wins, so a chosen order
   *  survives a reload and a shared link here the same way it does everywhere else. */
  const sortParam = params.get("sort") ?? (viewingSold ? "-sold_at" : "-imported_at");

  // Selection is per view, not cumulative.
  //
  // `selected` was never cleared when the server-side filter or page changed, so the
  // floating bar acted on rows the operator could no longer see — chosen under a filter
  // that had since been changed, or on a page they had left. Every one of the bar's actions
  // fires immediately on whatever is ticked, so clearing the selection here is the whole
  // protection rather than half of it. (This used to say Hold and Release confirmed with a
  // count. They never did — see the note on the removed dialog above.)
  const viewKey = params.toString();
  useEffect(() => {
    setSelected(new Set());
  }, [viewKey]);
  const query: AccountQuery = useMemo(
    () => ({
      availability: params.getAll("availability"),
      liveness: params.getAll("liveness"),
      disposition: params.getAll("disposition"),
      undispositioned: params.get("undispositioned") === "true" ? true : undefined,
      twofa_waiting: params.get(TWOFA_WAITING) === "true" ? true : undefined,
      // The **never signed in** filter (§240): isolate the cloud-password-wall sessions from
      // the genuinely-revoked numbers they sit beside in Dead. Orthogonal to the tabs, like
      // `has_2fa` and `import` — shown as a removable chip when it is on.
      twofa_wall: params.get("twofa_wall") === "true" ? true : undefined,
      country: params.getAll("country"),
      q: params.get("q") ?? undefined,
      has_2fa: params.get("has_2fa") === "true" ? true : params.get("has_2fa") === "false" ? false : undefined,
      stale: params.get("stale") === "true" ? true : undefined,
      country_ambiguous: params.get("ambiguous") === "true" ? true : undefined,
      // "Ready" is not an availability — it is today's answer about an account that is
      // already sellable, so it rides beside the availability filter rather than inside it.
      ready: params.get("ready") === "true" ? true : undefined,
      import_id: params.get("import") ? Number(params.get("import")) : undefined,
      page,
      page_size: pageSize,
      sort: sortParam,
    }),
    [params, page, pageSize, sortParam],
  );

  // Fast while the worker is expected to be doing something the operator just asked for,
  // slow the rest of the time. The three queries move together so the rows and the badges
  // above them never disagree about the same moment.
  const beat = () => (Date.now() < busyUntil ? 3_000 : 20_000);
  const accounts = useQuery({
    queryKey: inventoryAccountsQueryKey(query),
    queryFn: () => api.accounts(query),
    placeholderData: (previous) => previous,
    refetchInterval: beat,
  });
  const stats = useQuery({ queryKey: ["account-stats"], queryFn: api.accountStats, refetchInterval: beat });
  const inventorySnapshot = inventorySnapshotState({
    stats: stats.data,
    accounts: accounts.data,
    query,
    statsError: stats.isError,
    accountsError: accounts.isError,
    statsFetching: stats.isFetching,
    accountsFetching: accounts.isFetching,
    accountsPlaceholder: accounts.isPlaceholderData,
  });
  const refreshSnapshot = () => {
    void Promise.all([accounts.refetch(), stats.refetch()]);
  };
  /* Loading and a change of view are **said, not drawn** (`quiet`): to a screen reader, while
     the skeleton rows, the breathing tab counts and the dimmed rows show them on screen. As
     banners they pushed the whole page down and pulled it back up on every load and every poll
     — the layout the operator saw break (UI-UX §7: *no layout shift*). The three below need a
     decision, so they stay banners. */
  const snapshotNotice =
    inventorySnapshot.state === "loading"
      ? {
          tone: "info" as const,
          quiet: true,
          message: "Loading inventory rows and counts. Missing data is unknown—not zero—and bulk actions are paused.",
        }
      : inventorySnapshot.state === "refreshing"
        ? {
            tone: "info" as const,
            quiet: true,
            message: "Loading this view. The rows on screen belong to the previous one until it arrives, and bulk actions wait for it.",
          }
        : inventorySnapshot.state === "error"
          ? {
              tone: "bad" as const,
              quiet: false,
              message: "Inventory data could not be loaded. This is not an empty inventory; retry before acting.",
            }
          : inventorySnapshot.state === "stale"
            ? {
                tone: "bad" as const,
                quiet: false,
                message: "A refresh failed. Showing the last successful data where available; bulk actions are paused until a fresh snapshot loads.",
              }
            : inventorySnapshot.state === "reconciling"
              ? {
                  tone: "warn" as const,
                  quiet: false,
                  message: "Inventory totals do not reconcile. Bulk actions are paused; refresh both counts and rows.",
                }
              : null;
  /* A failed load takes the ticks with it. Totals that disagree do not: two answers taken a
     moment apart while the worker moves stock disagree for one poll, and the actions are paused
     until they agree anyway — wiping the ticks threw away the operator's choice over a timing. */
  useEffect(() => {
    if (["error", "stale"].includes(inventorySnapshot.state)) {
      setSelected(new Set());
    }
  }, [inventorySnapshot.state]);
  const prices = useQuery({ queryKey: ["prices"], queryFn: () => api.prices() });
  const buyers = useQuery({ queryKey: ["buyers", false], queryFn: () => api.buyers() });
  /** A buyer's own name, falling back to its key — a sale can name a buyer since removed, and
   *  a row that says `tg_get2` is still better than one that says nothing. */
  const buyerName = useCallback(
    (key: string) => buyers.data?.find((b) => b.key === key)?.display_name ?? key,
    [buyers.data],
  );
  // Shared with the frame's own poll (same key), so this costs nothing extra. It is here for
  // one line of text: how much work is in front of a run that has not started yet.
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });

  /* Find the run the operator just started, so the console can watch it. It exists only once
     the worker claims the task, so this polls the run list briefly and takes the newest one
     that began after the click. */
  const startedRun = useQuery({
    queryKey: ["runs", "latest"],
    queryFn: () => api.runs(),
    enabled: watchSince !== null,
    refetchInterval: 1200,
  });

  /* Every run that is still going.
   *
   * Runs can overlap now — one per connected account — which is the point: twenty German
   * numbers through one Telegram account while thirty Venezuelan go through another. That
   * only works if both can be *reached*. The run list came off this page deliberately (§121)
   * and the note left behind said what it cost: no way back into a console that was closed.
   * With one run that was a small loss; with several it is the feature.
   *
   * Polls only while something is live, and stops the moment nothing is. */
  const liveRuns = useQuery({
    queryKey: ["runs", "live"],
    queryFn: () => api.runs(),
    refetchInterval: (query) =>
      (query.state.data ?? []).some((run) => LIVE_RUN_STATES.has(run.state)) ? 4000 : 20000,
  });
  /* Every state the board calls live, not `running` alone — a run mid-`stopping` is still in a
     buyer's chat, and a `queued` one is the workflow just started. Both belong behind a button
     that says *live*, and the second is why the poll widened too: it used to slow to twenty
     seconds for exactly the run somebody was waiting on. */
  const running = (liveRuns.data ?? []).filter((run) => LIVE_RUN_STATES.has(run.state));
  useEffect(() => {
    if (watchSince === null) return;
    const newest = startedRun.data?.[0];
    if (!newest?.started_at) return;
    // A little slack: `started_at` is stamped server-side and the request took a moment.
    if (Date.parse(newest.started_at) >= watchSince - 10_000) {
      setWatchSince(null);
      openConsole(newest.id);
    }
    // `openConsole` closes over the current params; the effect keys on the run data.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [startedRun.data, watchSince]);

  /* There is no run list on this page any more, and so no poll for one. The console still
     opens by itself when a run starts (`startedRun` above), and the Dashboard carries the
     last run. What went with the menu is the way back into a console that was *closed*. */

  // Arriving here asks "what can I sell?", so the page prefers to open on Sellable. But a
  // fresh import has nothing sellable yet, and a blank "no accounts match" would hide the
  // stock just brought in — so decide once the counts are in: default to Sellable only when
  // there is some, and otherwise leave it on All. Applied once per mount; an explicit filter
  // (e.g. a deep link) is left untouched, and clicking a filter afterwards sticks.
  const defaulted = useRef(false);
  useEffect(() => {
    if (defaulted.current) return;
    if (params.getAll("availability").length > 0) {
      defaulted.current = true; // an explicit filter — leave it alone
      return;
    }
    if (!stats.data) return; // wait for the counts before choosing
    defaulted.current = true;
    if (params.get("ready") === "true") return; // a deep link to Ready
    const next = new URLSearchParams(params);
    // Land on what can be sold. Anything an import took in but Telegram has not answered
    // for yet is under "Awaiting proof", and everything is under All — nothing is hidden,
    // it simply is not the first thing shown.
    if ((stats.data.by_availability?.["sellable"] ?? 0) > 0) next.append("availability", "sellable");
    else return;
    setParams(next, { replace: true });
  }, [stats.data, params, setParams]);

  /** country → the best live price and who pays it. Recomputed as prices move. */
  const best = useMemo(() => {
    /* Short names, because this ends up in a hundred-pixel cell under a price, on every row.
       `TG-LioN | API` truncates there; `TG_Lion` does not. `short_name` is a column on the
       buyer, editable on the Buyers page, and falling back to the display name means a buyer
       added later reads correctly without anyone remembering the field exists. */
    const names = new Map(
      (buyers.data ?? []).map((b) => [b.key, b.short_name?.trim() || b.display_name]),
    );
    const active = new Set((buyers.data ?? []).filter((b) => b.active).map((b) => b.key));

    /* Every offer per country, best first — not just the winner.
     *
     * One winner was two lies at once. **Buyers tie**: when three pay $1.00 for Germany, the
     * cell named whichever the price list happened to yield first and the other two were
     * invisible, so the operator could not see that the choice was free. And a single figure
     * cannot answer *what if that buyer is full tomorrow* — the runner-up is the number that
     * says how much a country is really worth to us, and it was nowhere on the page. */
    const byCountry = new Map<string, { cents: number; buyer: string; name: string }[]>();
    for (const row of prices.data ?? []) {
      // A country you shut for a buyer is not worth anything from that buyer (§242).
      if (!active.has(row.buyer) || row.capacity === "full" || row.closed_by) continue;
      const list = byCountry.get(row.country_iso) ?? [];
      list.push({
        cents: row.price_cents,
        buyer: row.buyer,
        name: names.get(row.buyer) ?? row.buyer,
      });
      byCountry.set(row.country_iso, list);
    }

    const map = new Map<string, BestPrice>();
    for (const [iso, offers] of byCountry) {
      // Price descending, then name, so a tie is drawn in a stable order rather than in
      // whatever order the price list arrived in.
      offers.sort((a, b) => b.cents - a.cents || a.name.localeCompare(b.name));
      const top = offers[0];
      const tied = offers.filter((offer) => offer.cents === top.cents);
      // The *second price*, and everyone who pays it — not the second offer in the list. With
      // three buyers at $1.00 and two at $0.90, the runner-up is $0.90 and it is both of them.
      const nextCents = offers.find((offer) => offer.cents < top.cents)?.cents ?? null;
      const runnersUp =
        nextCents === null ? [] : offers.filter((offer) => offer.cents === nextCents);
      map.set(iso, {
        cents: top.cents,
        buyer: top.buyer,
        name: top.name,
        // Every buyer paying the top price, best-first — one entry when nobody ties.
        tied,
        runnersUp,
      });
    }
    return map;
  }, [prices.data, buyers.data]);

  /* The table, the tab counts and the "ready to sell" header are three queries over the
     same facts. Refreshing only the first left the badges describing the inventory as it
     was up to 30s ago — and since D41 a verification can *remove* an account, so a stale
     count is not merely late, it is wrong. */
  const refreshInventory = ({ worker = false }: { worker?: boolean } = {}) => {
    ["accounts", "account-stats", "readiness-summary"].forEach((key) =>
      queryClient.invalidateQueries({ queryKey: [key] }),
    );
    // Queued work is not finished work: keep watching for a while so the verdict appears
    // on its own rather than on the next slow tick.
    if (worker) setBusyUntil(Date.now() + 90_000);
  };

  const bulk = useMutation({
    mutationFn: ({ action, phones }: { action: BulkActionKind; phones: string[] }) =>
      runIfInventoryActionable(inventorySnapshot, () =>
        api.bulk(action, phones, action === "hold" ? "held from inventory" : undefined),
      ),
    onSuccess: (result) => {
      setSelected(new Set());
      refreshInventory({ worker: QUEUES_WORK.has(result.action) });
      // One word per action rather than a ladder of ternaries: the list grew a rung every
      // time the bar learnt an action, and a fate — which is most of them — reached the
      // bottom of it to be spelled out generically anyway.
      const verb = VERB[result.action] ?? `moved to ${result.action}`;
      // A skip is the one thing the operator cannot see for themselves, so it is said first.
      const hint = result.skipped.length
        ? `${result.skipped.length} skipped: ${result.skipped[0].reason}`
        : HINT[result.action];
      toast.success(`${result.changed} account${result.changed === 1 ? "" : "s"} ${verb}`, hint);
    },
    onError: (error) => toast.error("That did not work", problemOf(error)?.detail),
  });

  /** Every unreachable account, whatever page it is on. The per-row and bulk-selection
   *  actions still cover any account the operator picks; this one exists because the header
   *  button's whole job is "all of them", and it used to mean "all of them on this page". */
  const freshExitAll = useMutation({
    mutationFn: () =>
      runIfInventoryActionable(inventorySnapshot, () => api.reproxyUnreachable()),
    onSuccess: (result) => {
      refreshInventory({ worker: true });
      toast.success(
        `${result.queued} account${result.queued === 1 ? "" : "s"} queued for a fresh exit`,
        result.queued < result.unreachable
          ? `${result.unreachable - result.queued} were already waiting for one.`
          : "Each gets a new exit IP in its own country, then is re-verified — a working one becomes sellable on its own.",
      );
    },
    onError: (error) => toast.error("That did not work", problemOf(error)?.detail),
  });

  /* Finish a sale whose sign-out did not happen.
   *
   * Not a new destructive path: `POST /offers/{id}/settle` is the resume that already existed,
   * and it re-checks everything the original sale checked — the run's confirm token over this
   * exact number, the hash-verified archive, and the safety window (D48). A sale recorded
   * *without* sign-out has no token, and the server refuses by name; the toast carries its
   * words rather than a guess made here. */
  const signOut = useMutation({
    mutationFn: (offerId: number) => api.settleOffer(offerId),
    onSuccess: () => {
      setSigningOut(null);
      refreshInventory({ worker: true });
      toast.success(
        "Sign-out queued",
        "The credential is archived, then signed out and deleted. The row updates when the worker is done.",
      );
    },
    onError: (error) => toast.error("Could not sign it out", problemOf(error)?.detail),
  });

  /* The same one-way door, once per unfinished sale.
   *
   * Not a new path and not a bulk `log_out`: `POST /offers/{id}/settle` is the resume that
   * already existed, it re-checks the run's confirm token over that exact number, the
   * hash-verified archive and the safety window (**D48**), and it is idempotent — what this
   * saves is opening twelve row menus, not a single check. In series rather than at once,
   * because every one of them writes; a refusal is counted and named rather than stopping
   * the others. */
  const signOutMany = useMutation({
    mutationFn: async (offerIds: number[]) =>
      runIfInventoryActionable(inventorySnapshot, async () => {
      const refused: string[] = [];
      let queued = 0;
      for (const id of offerIds) {
        try {
          await api.settleOffer(id);
          queued += 1;
        } catch (error) {
          refused.push(problemOf(error)?.detail ?? "refused without saying why");
        }
      }
      return { queued, refused };
      }),
    onSuccess: ({ queued, refused }) => {
      setSigningOutMany(null);
      setSelected(new Set());
      refreshInventory({ worker: true });
      if (queued === 0) {
        toast.error("Nothing was signed out", refused[0]);
        return;
      }
      toast.success(
        `${queued} sign-out${queued === 1 ? "" : "s"} queued`,
        refused.length
          ? `${refused.length} refused: ${refused[0]}`
          : "Each credential is archived and hash-verified, then signed out and deleted. The rows follow when the worker is done.",
      );
    },
    onError: (error) => toast.error("Could not sign them out", problemOf(error)?.detail),
  });

  const endSessionsOne = useMutation({
    mutationFn: (phone: string) => api.endOtherSessions(phone),
    onSuccess: (_task, phone) => {
      toast.info("Signing the other devices out", `+${phone}`);
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
    },
    onError: (error) => toast.error("Couldn't queue it", problemOf(error)?.detail),
  });
  /* ---- URL helpers -------------------------------------------------------- */
  const patch = (key: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (value === null || value === "") next.delete(key);
    else next.set(key, value);
    if (key !== "page") next.delete("page");
    setParams(next, { replace: true });
  };
  const drop = (key: string, value?: string) => () => {
    const next = new URLSearchParams(params);
    if (value === undefined) next.delete(key);
    else {
      const kept = next.getAll(key).filter((entry) => entry !== value);
      next.delete(key);
      kept.forEach((entry) => next.append(key, entry));
    }
    next.delete("page");
    setParams(next, { replace: true });
  };

  const rows = accounts.data?.items ?? [];
  // Every account whose last dial never reached Telegram — the ones a fresh exit is for.
  // Counted over the whole inventory rather than the rows in view: the header button now acts
  // on all of them, and a button whose count and whose action describe different sets is worse
  // than no button. (`stats` and `accounts` share a poll, so the two never disagree by long.)
  const unreachable = stats.data?.unreachable;
  const total = accounts.data?.total;
  const pages = total === undefined ? null : Math.max(1, Math.ceil(total / pageSize));

  /* A page number the results no longer reach — walked back to the last one that exists.
   *
   * `page` is in the URL and `pages` comes from the answer, so the two part company whenever
   * the answer shrinks under a page number that was fine when it was written: stock sells, a
   * fate is applied to a batch, the twenty-second poll returns fewer, or a link from
   * yesterday is opened today. The server then returns an empty page and **every part of the
   * screen misreports it**: the empty state blames the filters and offers to clear them,
   * which does not help because the filters are not the problem; `PageRange` reads
   * `101–20 of 20 accounts`; and the stepper is not merely wrong but *gone*, because it draws
   * nothing at one page — so there was no control left on screen to get back with. The only
   * ways out were *Clear filters*, which also throws away the tab and every filter, and
   * editing the address bar.
   *
   * Only once the answer is this query's own (`isPlaceholderData` is the previous query's
   * rows still on screen), and never at `total === 0` — that is a genuinely empty result and
   * it belongs to the empty state. */
  useEffect(() => {
    if (accounts.isPlaceholderData || total === undefined || total === 0 || pages === null || page <= pages) return;
    const next = new URLSearchParams(params);
    if (pages <= 1) next.delete("page");
    else next.set("page", String(pages));
    setParams(next, { replace: true });
  }, [accounts.isPlaceholderData, total, page, pages, params, setParams]);

  // The Window column counts the buyer's clock down on its own now — one shared second, and
  // only the countdown cells re-render (`components/clock.tsx`), not this page.
  const activeDisposition = params.getAll("disposition");
  const undispositioned = params.get("undispositioned") === "true";
  const readyOnly = params.get("ready") === "true";
  const twofaWaiting = params.get(TWOFA_WAITING) === "true";

  /** One tab, one URL state. `ready` and `availability` are different axes, so selecting
   *  either must clear the other — otherwise "Ready" would silently keep whatever
   *  availability was selected before it and show a subset nobody asked for. */
  const setStateFilter = (value: string) => {
    const next = new URLSearchParams(params);
    next.delete("availability");
    next.delete("disposition");
    next.delete("undispositioned");
    next.delete(TWOFA_WAITING);
    next.delete("ready");
    next.delete("page");
    /* And the sort, so each tab opens on its own default.
       Sold now orders by the sale date and the others by the import date, and a `?sort=` left
       behind by a header clicked on the previous tab would quietly win over both — the Sold
       tab would open on import order again with nothing on screen saying why. It also fixes
       the older half of this: the tabs do not show the same columns, so *Worth*, sorted on
       Sellable, followed the operator to Sold where there is no such column to sort by. */
    next.delete("sort");
    next.delete(CLIENT_SORT_KEY);
    if (value === "ready") next.set("ready", "true");
    else if (value === TWOFA_WAITING) next.set(TWOFA_WAITING, "true");
    else if ((FATES as readonly string[]).includes(value)) next.append("disposition", value);
    else if (value === "quarantined") {
      // *Set aside* is generic quarantine only — the fated ones (frozen/banned/dead/deleted)
      // each have their own tab, so this narrows to the accounts with no disposition.
      next.append("availability", "quarantined");
      next.set("undispositioned", "true");
    } else if (value && value !== "multi") next.append("availability", value);
    setParams(next, { replace: true });
  };
  /* ---- what can actually be sold ----------------------------------------------
     Which rows the server calls ready. Read by the banner below (ready stock and nothing
     connected to sell it) and by the selection bar's note — **not** by anything that ticks a
     box. This block used to describe the opposite in its own heading and first paragraph
     ("what the page ticks … are ticked on arrival"), eight lines above the note recording
     that the operator had that taken out on 2026-09-07, so the file told a reader the one
     thing about this page the operator had explicitly reversed. */
  const readyRows = rows.filter((row) => row.ready);
  /** Can anything actually carry an offer? Readiness asks seven questions about the account
   *  and none about the app, so with nothing connected every sellable account still reads *ready*
   *  and a run refuses at the last moment. The count comes from `seller_choices` server-side,
   *  which is the rule the run itself uses — not a second copy of it in the browser. */
  const canSell = stats.data ? stats.data.sellers_ready > 0 : undefined;

  /* Nothing is ticked on arrival (2026-09-07, at the operator's instruction).
     The page used to tick every ready row as it loaded, so opening
     `?availability=sellable` put a selection bar over the table reading *19 selected · ready
     to sell* before anyone had touched anything. The reasoning was that the rows the server
     calls ready are the answer to the question the page is opened with — but a selection is
     the operator's statement about what they are about to act on, and a page that makes it
     for them means every visit begins by undoing it. Selecting nineteen rows is one click on
     the header checkbox; unselecting nineteen you did not ask for is a decision you have to
     notice you need to make. */

  /* Is anything actually narrowing this list — which decides what the empty state says and
     whether it offers to clear anything.
     `col.sort` and `run` were missing from the exceptions, and neither narrows a thing: the
     first is a sort the server cannot do (*Worth*, *Ready*), the second is the run console
     being open over the table. Either one present on a tab that is legitimately empty turned
     "No accounts yet" into "No accounts match these filters · Try clearing a filter", with a
     button that clears the whole view and changes nothing about why the table is empty. */
  const NOT_A_FILTER = ["page", "sort", "size", CLIENT_SORT_KEY, "run"];
  const hasFilters = [...params.keys()].some((key) => !NOT_A_FILTER.includes(key));
  const mix = stats.data?.by_availability ?? {};
  const dispo = stats.data?.by_disposition ?? {};
  /** A tab's count, or `null` while the counts are still on their way — drawn as a breathing
   *  placeholder the size of a count, so the tab neither reads zero nor widens when it lands. */
  const countForState = (value: number | undefined) => (stats.data ? value ?? 0 : null);
  // *Set aside* is generic quarantine: everything quarantined that carries no fate. The
  // fated ones (frozen/banned/dead/deleted) are also `quarantined` but each has its own tab,
  // so subtract them or the same account is counted twice.
  const fatedTotal = FATES.reduce((sum, fate) => sum + (dispo[fate] ?? 0), 0);
  const setAsideGeneric = (mix.quarantined ?? 0) - fatedTotal;

  /* ---- table ↔ URL ---------------------------------------------------------- */
  // Availability is not here: the Status column no longer carries a filter (the quick tabs
  // are its one control), so only the axes the tabs do not cover remain — country and
  // health (liveness). The 2FA gap was a third; its column is gone, so its filter is a chip
  // now (below) rather than a control with no column to hang off.
  /* Two kinds of column filter, and the difference used to lose one of them.
   *
   * `country` and `health` are **server** axes: they become query parameters and the API
   * returns fewer rows. Everything else — *Worth* is the one that matters — is derived in the
   * browser from the live price list, which the API knows nothing about.
   *
   * This function used to read `next.country` and `next.health` and drop the rest on the
   * floor; and because it exists at all, the table believed the server had filtered and
   * applied none of them itself. So picking a best buyer in the *Worth* menu set a chip,
   * changed nothing, and read as broken. Client-side keys are now carried in the URL under
   * `col.<key>` — the table applies them (columns not marked `serverFilter`), and they
   * survive a reload and a shared link like every other filter on this page. */
  const CLIENT_FILTER_PREFIX = "col.";
  const countryFilters = params.getAll("country");
  if (params.get("ambiguous") === "true") countryFilters.push("ambiguous");
  const healthFilters = params.getAll("liveness");
  if (params.get("has_2fa") === "true") healthFilters.push("has_2fa");
  if (params.get("has_2fa") === "false") healthFilters.push("no_2fa");
  if (params.get("stale") === "true") healthFilters.push("stale");

  const columnFilters: Record<string, string> = {
    country: countryFilters.join(","),
    health: healthFilters.join(","),
  };
  for (const [key, value] of params.entries()) {
    if (key.startsWith(CLIENT_FILTER_PREFIX) && value) {
      columnFilters[key.slice(CLIENT_FILTER_PREFIX.length)] = value;
    }
  }
  const onColumnFilters = (next: Record<string, string>) => {
    const search = new URLSearchParams(params);
    search.delete("page");
    // Clear previous server-backed column params
    for (const key of ["country", "liveness", "ambiguous", "has_2fa", "stale"]) search.delete(key);
    for (const key of [...search.keys()]) {
      if (key.startsWith(CLIENT_FILTER_PREFIX)) search.delete(key);
    }
    (next.country ?? "")
      .split(",")
      .filter(Boolean)
      .forEach((iso) => {
        if (iso === "ambiguous") search.set("ambiguous", "true");
        else search.append("country", iso.toLowerCase());
      });
    (next.health ?? "")
      .split(",")
      .filter(Boolean)
      .forEach((val) => {
        if (["alive", "unknown", "dead", "banned"].includes(val)) {
          search.append("liveness", val);
        } else if (val === "has_2fa") {
          search.set("has_2fa", "true");
        } else if (val === "no_2fa") {
          search.set("has_2fa", "false");
        } else if (val === "stale") {
          search.set("stale", "true");
        }
      });
    for (const [key, value] of Object.entries(next)) {
      if (key === "country" || key === "health" || !value) continue;
      search.set(CLIENT_FILTER_PREFIX + key, value);
    }
    setParams(search, { replace: true });
  };

  /* Two kinds of sort, and the second used to be thrown away.
   *
   * `SERVER_SORT` maps a column to a `?sort=` the API understands. Anything outside it was
   * answered with `patch("sort", null)` — *there is no server column for this, so sort by
   * nothing* — and because `onSortChange` exists at all the table sorted nothing either. That
   * is why *Worth* carried a `sortValue` nobody could reach: the price is derived in the
   * browser from the live price list, and `?sort=worth` means nothing to the API.
   *
   * A key the server does not know now rides in the URL as `col.sort` and the table orders by
   * it, exactly as `col.<key>` does for a filter. */
  const sort: SortState = useMemo(() => {
    if (sortParam) {
      const desc = sortParam.startsWith("-");
      const server = sortParam.replace(/^-/, "");
      const key = Object.entries(SERVER_SORT).find(([, value]) => value === server)?.[0];
      if (key) return { key, dir: desc ? "desc" : "asc" };
    }
    const client = params.get(CLIENT_SORT_KEY) ?? "";
    if (!client) return null;
    return { key: client.replace(/^-/, ""), dir: client.startsWith("-") ? "desc" : "asc" };
  }, [sortParam, params]);

  const onSortChange = (next: SortState) => {
    const search = new URLSearchParams(params);
    search.delete("page");
    search.delete("sort");
    search.delete(CLIENT_SORT_KEY);
    if (next) {
      const prefix = next.dir === "desc" ? "-" : "";
      if (SERVER_SORT[next.key]) search.set("sort", prefix + SERVER_SORT[next.key]);
      else search.set(CLIENT_SORT_KEY, prefix + next.key);
    }
    setParams(search, { replace: true });
  };

  const extraChips: FilterChip[] = [];
  // `ready` lives outside the availability chips, so without this it filtered the table
  // with nothing on screen saying so and nothing to click to undo it.
  if (readyOnly)
    extraChips.push({ key: "ready", label: "", value: "ready to sell", onRemove: drop("ready") });
  if (params.get("stale") === "true") extraChips.push({ key: "stale", label: "", value: "stale", onRemove: drop("stale") });
  /* The Number column's neighbour used to be a 2FA column, and it carried this filter. The
     column is gone and the server still honours `has_2fa`, so a bookmark or a link that
     carries it would otherwise filter the table with nothing on screen saying so — exactly
     what the `ready` chip above exists to prevent. */
  if (params.get("has_2fa") === "true")
    extraChips.push({ key: "has_2fa", label: "2FA", value: "set", onRemove: drop("has_2fa") });
  if (params.get("has_2fa") === "false")
    extraChips.push({ key: "has_2fa", label: "2FA", value: "not set", onRemove: drop("has_2fa") });
  /* The wall filter is orthogonal to the tabs, so — like `has_2fa` — a link or bookmark
     carrying it would otherwise narrow the table with nothing on screen saying so. */
  if (params.get("twofa_wall") === "true")
    extraChips.push({ key: "twofa_wall", label: "", value: "never signed in", onRemove: drop("twofa_wall") });
  if (params.get("ambiguous") === "true") extraChips.push({ key: "ambiguous", label: "", value: "no country", onRemove: drop("ambiguous") });
  if (params.get("import")) extraChips.push({ key: "import", label: "import", value: `#${params.get("import")}`, onRemove: drop("import") });

  /* Which buyers would take something on this page, and how much of it each would take.
   *
   * Built from the rows in view for the same reason the country list is: a buyer that would
   * take nothing here is a filter that empties the table. */
  /* ---- Rich multi-filter option builders for every column ------------------- */

  /** 1. Country & Delivery Options */
  const countryOptions = useMemo(() => {
    const counts = new Map<string, number>();
    let ambiguousCount = 0;
    for (const row of rows) {
      if (!row.country_iso) {
        ambiguousCount++;
      } else {
        counts.set(row.country_iso, (counts.get(row.country_iso) ?? 0) + 1);
      }
    }
    const list = [...counts.entries()]
      .sort((a, b) => b[1] - a[1] || countryName(a[0]).localeCompare(countryName(b[0])))
      .map(([iso, count]) => ({
        value: iso,
        label: `${countryName(iso)} (${iso.toUpperCase()}) · ${count}`,
      }));
    if (ambiguousCount > 0) {
      list.push({ value: "ambiguous", label: `No Country / Ambiguous · ${ambiguousCount}` });
    }
    return list;
  }, [rows]);

  /** 2. Status & Readiness Options */
  const statusOptions = useMemo(() => {
    const counts = new Map<string, number>();
    const inc = (key: string) => counts.set(key, (counts.get(key) ?? 0) + 1);
    for (const row of rows) {
      inc(row.availability);
      if (row.availability === "sellable") {
        if (row.ready) inc("ready");
        else if (row.blocker) inc(row.blocker);
        else inc("blocked");
      }
      if (row.disposition) inc(`disp_${row.disposition}`);
      if (row.twofa_wall) inc("twofa_wall");
    }
    const labels: Record<string, string> = {
      sellable: "Sellable Stock",
      held: "Held Back",
      quarantined: "Quarantined",
      locked_2fa: "2FA Waiting",
      sold: "Sold",
      ready: "Ready to Sell Now",
      other_sessions: "Blocked: Other Devices",
      twofa_reset: "Waiting: 2FA Reset",
      sessions_cooldown: "Waiting: 24h Cooldown",
      unreachable: "Blocked: Exit Down",
      blocked: "Blocked (Other)",
      disp_frozen: "Fate: Frozen",
      disp_banned: "Fate: Banned",
      disp_dead: "Fate: Dead",
      disp_deleted: "Fate: Deleted",
      disp_duplicate: "Fate: Duplicate",
      twofa_wall: "Never Signed In (Wall)",
    };
    return [...counts.entries()]
      .filter(([, count]) => count > 0)
      .map(([key, count]) => ({
        value: key,
        label: `${labels[key] ?? BLOCKER_LABEL[key] ?? key} · ${count}`,
      }));
  }, [rows]);

  /** 3. Health & Security Options */
  const healthOptions = useMemo(() => {
    const counts = new Map<string, number>();
    const inc = (key: string) => counts.set(key, (counts.get(key) ?? 0) + 1);
    for (const row of rows) {
      inc(row.liveness);
      if (row.twofa_present) inc("has_2fa");
      else inc("no_2fa");
      if (row.is_stale) inc("stale");
      else inc("fresh");
      if (row.proxy_health) inc(`proxy_${row.proxy_health}`);
    }
    const labels: Record<string, string> = {
      alive: "Alive (Working)",
      unknown: "Unknown (Unchecked)",
      dead: "Dead (Revoked)",
      banned: "Banned by Telegram",
      has_2fa: "2FA Password Set",
      no_2fa: "No 2FA Password",
      fresh: "Fresh Check (< 24h)",
      stale: "Stale Check (> 24h)",
      proxy_alive: "Exit Proxy Up",
      proxy_dead: "Exit Proxy Down",
    };
    return [...counts.entries()]
      .filter(([, count]) => count > 0)
      .map(([key, count]) => ({
        value: key,
        label: `${labels[key] ?? key} · ${count}`,
      }));
  }, [rows]);

  /** 4. Worth & Best Buyer Options */
  const worthOptions = useMemo(() => {
    const counts = new Map<string, number>();
    const inc = (key: string) => counts.set(key, (counts.get(key) ?? 0) + 1);
    for (const row of rows) {
      const entry = row.country_iso ? best.get(row.country_iso) : undefined;
      if (!entry) {
        inc("tier_unpriced");
        continue;
      }
      if (entry.cents >= 150) inc("tier_high");
      else if (entry.cents >= 80) inc("tier_mid");
      else inc("tier_low");

      for (const offer of entry.tied) {
        inc(offer.name);
      }
    }
    const labels: Record<string, string> = {
      tier_high: "Tier: High Value ($1.50+)",
      tier_mid: "Tier: Standard ($0.80 - $1.49)",
      tier_low: "Tier: Budget (< $0.80)",
      tier_unpriced: "Tier: No Live Quote",
    };
    return [...counts.entries()]
      .filter(([, count]) => count > 0)
      .map(([key, count]) => ({
        value: key,
        label: `${labels[key] ?? key} · ${count}`,
      }));
  }, [rows, best]);

  /** 5. Account Age & Registration Outcome Options */
  const registeredOptions = useMemo(() => {
    const counts = new Map<string, number>();
    const inc = (key: string) => counts.set(key, (counts.get(key) ?? 0) + 1);
    const now = Date.now();
    for (const row of rows) {
      if (!row.register_time) {
        inc("age_unknown");
      } else {
        const days = (now - new Date(row.register_time).getTime()) / 86_400_000;
        if (days < 7) inc("age_fresh");
        else if (days < 30) inc("age_month");
        else if (days < 180) inc("age_quarter");
        else if (days < 365) inc("age_year");
        else inc("age_vintage");
      }
      if (row.reg_outcome) inc(`outcome_${row.reg_outcome}`);
    }
    const labels: Record<string, string> = {
      age_fresh: "Fresh (< 7 days)",
      age_month: "1 Month (7 - 30 days)",
      age_quarter: "Aged (1 - 6 months)",
      age_year: "Mature (6 - 12 months)",
      age_vintage: "Vintage (> 1 year)",
      age_unknown: "Age Unknown",
      outcome_registered: "Outcome: Fresh Signup",
      outcome_adopted: "Outcome: Adopted Session",
      outcome_2fa: "Outcome: 2FA Workable",
    };
    return [...counts.entries()]
      .filter(([, count]) => count > 0)
      .map(([key, count]) => ({
        value: key,
        label: `${labels[key] ?? key} · ${count}`,
      }));
  }, [rows]);

  /** 6. Import Batch & Arrival Timeframe Options */
  const importedOptions = useMemo(() => {
    const counts = new Map<string, number>();
    const inc = (key: string) => counts.set(key, (counts.get(key) ?? 0) + 1);
    const now = Date.now();
    for (const row of rows) {
      const days = (now - new Date(row.imported_at).getTime()) / 86_400_000;
      if (days < 1) inc("imp_today");
      else if (days < 3) inc("imp_3d");
      else if (days < 7) inc("imp_7d");
      else if (days < 30) inc("imp_30d");
      else inc("imp_older");

      if (row.import_id) inc(`batch_${row.import_id}`);
    }
    const labels: Record<string, string> = {
      imp_today: "Arrived Today",
      imp_3d: "Past 3 Days",
      imp_7d: "Past 7 Days",
      imp_30d: "Past 30 Days",
      imp_older: "Older than 30 Days",
    };
    return [...counts.entries()]
      .filter(([, count]) => count > 0)
      .map(([key, count]) => ({
        value: key,
        label: `${key.startsWith("batch_") ? `Batch #${key.replace("batch_", "")}` : (labels[key] ?? key)} · ${count}`,
      }));
  }, [rows]);

  /** 7. Notes Options */
  const noteOptions = useMemo(() => {
    const counts = new Map<string, number>();
    const inc = (key: string) => counts.set(key, (counts.get(key) ?? 0) + 1);
    for (const row of rows) {
      if (row.notes && row.notes.trim()) {
        inc("has_note");
        if (row.notes.toLowerCase().includes("buyer")) inc("note_buyer");
        if (row.notes.toLowerCase().includes("password") || row.notes.toLowerCase().includes("2fa")) inc("note_2fa");
      } else {
        inc("no_note");
      }
    }
    const labels: Record<string, string> = {
      has_note: "Has Note",
      no_note: "No Note (Empty)",
      note_buyer: "Buyer Feedback",
      note_2fa: "2FA / Password Info",
    };
    return [...counts.entries()]
      .filter(([, count]) => count > 0)
      .map(([key, count]) => ({
        value: key,
        label: `${labels[key] ?? key} · ${count}`,
      }));
  }, [rows]);

  /** 8. Sold View Options */
  const soldByOptions = useMemo(() => {
    const counts = new Map<string, number>();
    for (const row of rows) {
      if (!row.sold_by) continue;
      counts.set(row.sold_by, (counts.get(row.sold_by) ?? 0) + 1);
    }
    return [...counts.entries()].map(([k, c]) => ({ value: k, label: `${k} · ${c}` }));
  }, [rows]);

  const soldToOptions = useMemo(() => {
    const counts = new Map<string, number>();
    for (const row of rows) {
      if (!row.sold_to) continue;
      const name = buyerName(row.sold_to);
      counts.set(name, (counts.get(name) ?? 0) + 1);
    }
    return [...counts.entries()].map(([k, c]) => ({ value: k, label: `${k} · ${c}` }));
  }, [rows, buyerName]);

  const soldQuotedOptions = useMemo(() => {
    const counts = new Map<string, number>();
    const inc = (k: string) => counts.set(k, (counts.get(k) ?? 0) + 1);
    for (const row of rows) {
      if (row.sold_quoted_cents === null || row.sold_quoted_cents === undefined) {
        inc("unquoted");
      } else if (row.sold_quoted_cents >= 150) {
        inc("high");
      } else if (row.sold_quoted_cents >= 80) {
        inc("mid");
      } else {
        inc("low");
      }
    }
    const labels: Record<string, string> = {
      high: "High Quote ($1.50+)",
      mid: "Standard Quote ($0.80 - $1.49)",
      low: "Budget Quote (< $0.80)",
      unquoted: "No Quote Stated",
    };
    return [...counts.entries()]
      .filter(([, c]) => c > 0)
      .map(([k, c]) => ({ value: k, label: `${labels[k] ?? k} · ${c}` }));
  }, [rows]);

  const soldPriceOptions = useMemo(() => {
    const counts = new Map<string, number>();
    const inc = (k: string) => counts.set(k, (counts.get(k) ?? 0) + 1);
    for (const row of rows) {
      if (row.sold_unpriced) {
        inc("unpriced");
      } else {
        const cents = row.sold_price_cents ?? 0;
        if (cents >= 150) inc("high");
        else if (cents >= 80) inc("mid");
        else inc("low");
      }
      if (underQuote(saleOf(row))) {
        inc("underquote");
      }
    }
    const labels: Record<string, string> = {
      high: "High Value ($1.50+)",
      mid: "Standard ($0.80 - $1.49)",
      low: "Budget (< $0.80)",
      underquote: "Paid Under Quote",
      unpriced: "Unstated / Pending",
    };
    return [...counts.entries()]
      .filter(([, c]) => c > 0)
      .map(([k, c]) => ({ value: k, label: `${labels[k] ?? k} · ${c}` }));
  }, [rows]);

  const soldVerifiedOptions = useMemo(() => {
    const counts = new Map<string, number>();
    const inc = (k: string) => counts.set(k, (counts.get(k) ?? 0) + 1);
    for (const row of rows) {
      const word = verifiedWord(saleOf(row));
      if (word) inc(word);
    }
    const labels: Record<string, string> = {
      verified: "Verified (Paid Confirmed)",
      pending: "Pending Verification",
      refused: "Refused / Disputed",
      blocked: "Blocked by Buyer",
    };
    return [...counts.entries()]
      .filter(([, c]) => c > 0)
      .map(([k, c]) => ({ value: k, label: `${labels[k] ?? k} · ${c}` }));
  }, [rows]);

  const soldWhenOptions = useMemo(() => {
    const counts = new Map<string, number>();
    const inc = (k: string) => counts.set(k, (counts.get(k) ?? 0) + 1);
    const now = Date.now();
    for (const row of rows) {
      if (!row.sold_at) continue;
      const days = (now - new Date(row.sold_at).getTime()) / 86_400_000;
      if (days < 1) inc("today");
      else if (days < 3) inc("3d");
      else if (days < 7) inc("7d");
      else if (days < 30) inc("30d");
      else inc("older");
    }
    const labels: Record<string, string> = {
      today: "Sold Today",
      "3d": "Past 3 Days",
      "7d": "Past 7 Days",
      "30d": "Past 30 Days",
      older: "Older than 30 Days",
    };
    return [...counts.entries()]
      .filter(([, c]) => c > 0)
      .map(([k, c]) => ({ value: k, label: `${labels[k] ?? k} · ${c}` }));
  }, [rows]);

  const soldWindowOptions = useMemo(() => {
    const counts = new Map<string, number>();
    const inc = (k: string) => counts.set(k, (counts.get(k) ?? 0) + 1);
    const now = Date.now();
    for (const row of rows) {
      if (!row.sold_at) continue;
      const sale = saleOf(row);
      if (sale.verified_at || sale.rejected_at || sale.blocked_at) {
        inc("closed");
      } else if (sale.verification_deadline_at) {
        const left = new Date(sale.verification_deadline_at).getTime() - now;
        if (left > 0) inc("open");
        else inc("overdue");
      } else {
        inc("nowindow");
      }
    }
    const labels: Record<string, string> = {
      open: "Inside Window (Running)",
      overdue: "Window Expired (Overdue)",
      closed: "Window Closed (Resolved)",
      nowindow: "No Window Set",
    };
    return [...counts.entries()]
      .filter(([, c]) => c > 0)
      .map(([k, c]) => ({ value: k, label: `${labels[k] ?? k} · ${c}` }));
  }, [rows]);

  const soldHowOptions = useMemo(() => {
    const counts = new Map<string, number>();
    const inc = (k: string) => counts.set(k, (counts.get(k) ?? 0) + 1);
    for (const row of rows) {
      const said = saidWord(row.sold_said);
      const source = sourceWord(row.sold_source);
      if (said) inc(said);
      if (source) inc(source);
    }
    return [...counts.entries()]
      .filter(([, c]) => c > 0)
      .map(([k, c]) => ({ value: k, label: `${k} · ${c}` }));
  }, [rows]);

  /* ---- columns --------------------------------------------------------------- */
  const baseColumns: Column<AccountSummary>[] = [
    {
      /* **How old the number is** — and how it came to be an account at all.
       *
       * This and *Imported* were one column, `dates`, two stamps stacked in a 150px cell. They
       * were merged on the reasoning that neither is read alone and only the gap between them
       * matters. That was wrong in the one way that counts: they answer different questions,
       * and the questions are asked at different moments. *Registered* is the number's age,
       * which is what a buyer pays for and what decides whether a country is worth offering;
       * *Imported* is our own logistics — which delivery this came in on, how long it has sat
       * here unsold. Stacked, neither could be sorted on (the merged column ordered by the
       * import while its heading led with the registration) and neither could be put away
       * without losing the other.
       *
       * Split at the operator's request, 2026-09-11 (§213). The old `dates` key is left behind
       * in whatever the View menu saved against it; both new keys are unknown to that store,
       * so both default to shown, which is the right answer for a column just asked for.
       */
      key: "registered",
      header: "Registered",
      width: "138px",
      sortable: true,
      serverSort: true,
      filter: "multi",
      filterLabel: "Account Age",
      options: registeredOptions,
      filterValue: (row) => {
        const tags: string[] = [];
        if (!row.register_time) {
          tags.push("age_unknown");
        } else {
          const days = (Date.now() - new Date(row.register_time).getTime()) / 86_400_000;
          if (days < 7) tags.push("age_fresh");
          else if (days < 30) tags.push("age_month");
          else if (days < 180) tags.push("age_quarter");
          else if (days < 365) tags.push("age_year");
          else tags.push("age_vintage");
        }
        if (row.reg_outcome) tags.push(`outcome_${row.reg_outcome}`);
        return tags;
      },
      value: (row) => row.register_time ?? "",
      render: (row) => (
        /* The day, then how long ago that was — `2h ago` alone cannot be matched against a
           delivery folder or a buyer's chat, and an absolute stamp alone makes the reader do
           the arithmetic this table exists to save them. Then what the registrator did. */
        <span className="flex flex-col items-start gap-0.5 leading-tight">
          <StampLine what="Registered" at={row.register_time} />
          <OutcomeMark value={row.reg_outcome} />
        </span>
      ),
    },
    {
      key: "phone",
      /* The number and its country in one cell.
         They were two columns and 420px between them, for one answer: *which number is this*.
         A number is only ever read together with its country — the country decides what it is
         worth and which buyer takes it — so they were always one fact laid out as two, and the
         flag says the second half in eighteen pixels where a column said it in two hundred.

         The **holder's name** went with the merge, at the operator's request. It is the name
         on the Telegram profile, it is not chosen by anybody here, and it is not how a number
         is identified, matched against a buyer's chat, or sold. It is still on the row's drawer
         and still searchable — `?q=` looks at it server-side — it simply stopped taking the
         line under every number in the table. */
      header: "Number",
      width: "252px",
      pin: true,
      required: true,
      sortable: true,
      serverSort: true,
      filter: "multi",
      filterLabel: "Country & Delivery",
      // The API takes `?country=`, so the rows that arrive are already narrowed.
      serverFilter: true,
      filterKey: "country",
      options: countryOptions,
      filterValue: (row) => (row.country_iso ? [row.country_iso] : ["ambiguous"]),
      value: (row) => row.phone,
      render: (row) => (
        <IdentityCell
          /* The flag is the mark. It was a generic phone glyph tinted by availability — the
             same icon on every row, saying what the Status column says two cells along. */
          mark={<Flag iso={row.country_iso} size={20} />}
          tone={
            row.availability === "sellable"
              ? "good"
              : row.availability === "quarantined"
                ? "bad"
                : row.availability === "sold"
                  ? soldTone(row)
                  : row.availability === "held" || row.availability === "locked_2fa"
                    ? "warn"
                    : "neutral"
          }
          /* Shown in full rather than masked behind a click.
             Masking was the older default here, and the reasoning was sound: this table is a
             working list of live credentials and screens get shared. The operator asked for
             the whole number, which is the trade they are entitled to make — reading a number
             off the screen to match it against a buyer's chat is the job this table exists
             for, and `+3469…8320` cannot be matched against anything. Nothing secret moved:
             **I7** covers passwords, `api_hash` and auth keys, and a phone number is none of
             those. The Sales table has read the same way since §136. */
          primary={
            <PhoneCell phone={row.phone} masked={row.phone_masked} dial={row.dial_code} reveal />
          }
          /* The country, and which delivery it came in on.
             The dial code stood here and is now in the number above it, where it belongs and
             where it is not said twice. Its place went to the import, which is the one fact
             about a row that this table could not otherwise answer: *which batch was this*,
             the question asked whenever a whole delivery turns out to be bad. The country
             copies like the number does — it is the other value typed into a buyer's chat by
             hand — with the same control, hidden until the row is hovered. */
          secondary={
            row.country_iso ? (
              <span className="group/c inline-flex items-center gap-1">
                <Tooltip tip={row.country_source ? `country from ${row.country_source}` : undefined}>
                  <span>
                    {row.country_name ?? countryName(row.country_iso)}
                  </span>
                </Tooltip>
                {row.import_id ? (
                  <Tooltip tip={`Taken in by import #${row.import_id}`}>
                    <span className="font-mono">
                      · #{row.import_id}
                    </span>
                  </Tooltip>
                ) : null}
                <span className="opacity-0 transition-opacity group-hover/c:opacity-100 focus-within:opacity-100 pointer-coarse:opacity-100">
                  <CopyButton
                    value={row.country_name ?? countryName(row.country_iso)}
                    label="Copy the country"
                  />
                </span>
              </span>
            ) : (
              <Tooltip tip="No reliable country — excluded from country-targeted runs (R4)">
                <span>
                  no country
                  {row.import_id ? <span className="font-mono"> · #{row.import_id}</span> : null}
                </span>
              </Tooltip>
            )
          }
        />
      ),
    },
    {
      key: "availability",
      header: "Status & Readiness",
      title: "Current lifecycle status and whether this account is ready to sell or blocked.",
      width: "172px",
      sortable: true,
      serverSort: true,
      filter: "multi",
      filterLabel: "Status & Readiness",
      options: statusOptions,
      value: (row) => row.availability,
      filterValue: (row) => {
        const tags: string[] = [row.availability];
        if (row.availability === "sellable") {
          if (row.ready) tags.push("ready");
          else if (row.blocker) tags.push(row.blocker);
          else tags.push("blocked");
        }
        if (row.disposition) tags.push(`disp_${row.disposition}`);
        if (row.twofa_wall) tags.push("twofa_wall");
        return tags;
      },
      render: (row) => {
        const isSellable = row.availability === "sellable";
        const waitingTarget = waitingOn(row);

        const readinessPill = waitingTarget ? (
          <Pill
            value={`in ${countdown(waitingTarget)}`}
            title={`${
              row.waiting_kind === "twofa_reset"
                ? "Telegram is removing the cloud password."
                : row.waiting_kind === "sessions"
                  ? "Telegram will let the other devices be signed out."
                  : "This row comes back on its own."
            } It becomes sellable on ${new Date(waitingTarget).toLocaleString()}, and the hourly sweep does it — there is nothing to click.`}
            kind="plain"
            size="sm"
            tone="info"
          />
        ) : isSellable ? (
          row.ready ? (
            <Pill value="ready" kind="plain" size="sm" tone="good" />
          ) : (
            <Pill
              value={row.blocker ? BLOCKER_LABEL[row.blocker] ?? row.blocker : "blocked"}
              title={[
                row.blocker ? BLOCKER_SENTENCE[row.blocker] ?? row.blocker : undefined,
                row.sessions_endable_at
                  ? `Telegram lets this session sign the other device out from ${new Date(row.sessions_endable_at).toLocaleString()} — a day after that session began. The hourly sweep does it then and this row becomes ready on its own.`
                  : row.blocker === "other_sessions"
                    ? "Telegram allows the reset now. The hourly sweep signs the other device out and this row becomes ready on its own."
                    : undefined,
              ]
                .filter(Boolean)
                .join("\n") || undefined}
              kind="plain"
              size="sm"
              tone={row.blocker === "other_sessions" ? "info" : "warn"}
            />
          )
        ) : null;

        return (
          <span className="inline-flex flex-col items-start gap-1">
            <span className="flex flex-wrap items-center gap-1.5">
              <Pill
                value={row.disposition ?? row.availability}
                dot
                tone={isSellable && !row.ready ? "neutral" : undefined}
                title={
                  isSellable && !row.ready && row.blocker
                    ? `sellable, but not right now — ${BLOCKER_SENTENCE[row.blocker] ?? row.blocker}`
                    : row.disposition
                      ? "set aside by hand"
                      : undefined
                }
              />
              {readinessPill}
            </span>

            {row.clearing ? (
              <Tooltip
                tip={
                  row.clearing === "running"
                    ? "Clear all data is running on this account now — photos, name, contacts, chats, at Telegram. When it is done the note says what went and the chats are read back."
                    : "Clear all data is queued for this account; the worker takes two at a time."
                }
              >
                <span className="text-2xs text-accent">
                  {row.clearing === "running" ? "clearing…" : "clear queued"}
                </span>
              </Tooltip>
            ) : row.waiting_until ? (
              <Tooltip
                tip={`${
                  row.waiting_kind === "twofa_reset"
                    ? "The cloud-password reset completes"
                    : row.waiting_kind === "sessions"
                      ? "The other devices can be signed out"
                      : "Comes back on its own"
                } at ${new Date(row.waiting_until).toLocaleString()}`}
              >
                <span className="max-w-[140px] truncate text-2xs text-faint">
                  until {new Date(row.waiting_until).toLocaleDateString(undefined, { day: "numeric", month: "short" })}
                </span>
              </Tooltip>
            ) : (
              row.held_reason && (
                <span className="max-w-[140px] truncate text-2xs text-faint">{row.held_reason}</span>
              )
            )}

            {row.twofa_wall && (
              <Tooltip tip="Saved at the cloud-password wall — the registrator never signed in. It waits in 2FA Waiting: a password reset needs a signed-in session, so only its password can open it. Not a fault of the number; the session was captured before sign-in.">
                <span className="text-2xs font-medium text-warn">never signed in</span>
              </Tooltip>
            )}
          </span>
        );
      },
    },
    {
      key: "health",
      // No `hideBelow`. This table scrolls sideways rather than dropping columns — see the
      // note on *Worth* below, and the same change on the Sales table.
      header: "Health",
      title: "Does the credential still sign in, when was that last proved, and is its exit up?",
      width: "170px",
      filter: "multi",
      filterLabel: "Health & Security",
      // `?liveness=` — the server narrows this one too.
      serverFilter: true,
      options: healthOptions,
      value: (row) => row.liveness,
      filterValue: (row) => {
        const tags: string[] = [row.liveness];
        if (row.twofa_present) tags.push("has_2fa");
        else tags.push("no_2fa");
        if (row.is_stale) tags.push("stale");
        else tags.push("fresh");
        if (row.proxy_health) tags.push(`proxy_${row.proxy_health}`);
        return tags;
      },
      render: (row) => <HealthCell row={row} />,
    },
    {
      key: "worth",
      // **This table scrolls rather than drops.** `hideBelow` used to take *Worth* below `md`
      // and *Health* below `lg`, and on the **Sold** tab it took the three columns that tab
      // exists for. A column removed by a media query is a column the operator did not choose
      // to put away and is not told about — while the *View* control, which does the same job,
      // says what it has hidden and gives it back. The table has scrolled sideways since it
      // had a `minWidth`; the pinned Actions column keeps its shadow while there is more to
      // reach. Asked and settled with the operator, 2026-09-10.
      header: "Worth",
      // +32px: the cell carries a runner-up line under the winner, and a tie draws more than
      // one name. Both are short names (`short_name`), which is what makes that fit. +18px
      // again when the runner-up came back onto the cell (2026-09-10): the second line is
      // `then $1.10 TG GET`, which is the first line plus a word.
      width: "168px",
      align: "right",
      // Filtered by who would pay or price tier, ordered by the money.
      sortable: true,
      filter: "multi",
      filterLabel: "Buyer & Price Tier",
      options: worthOptions,
      value: (row) => (row.country_iso ? (best.get(row.country_iso)?.name ?? "") : ""),
      /* Every buyer at the top price and price tier. */
      filterValue: (row) => {
        const tags: string[] = [];
        const entry = row.country_iso ? best.get(row.country_iso) : undefined;
        if (!entry) {
          tags.push("tier_unpriced");
        } else {
          if (entry.cents >= 150) tags.push("tier_high");
          else if (entry.cents >= 80) tags.push("tier_mid");
          else tags.push("tier_low");
          for (const offer of entry.tied) {
            tags.push(offer.name);
          }
        }
        return tags;
      },
      sortValue: (row) => (row.country_iso ? (best.get(row.country_iso)?.cents ?? 0) : 0),
      total: (shown) =>
        money(shown.reduce((sum, row) => sum + (row.country_iso ? (best.get(row.country_iso)?.cents ?? 0) : 0), 0)),
      render: (row) => {
        const entry = row.country_iso ? best.get(row.country_iso) : undefined;
        if (!entry) return <span className="text-xs text-faint">no price</span>;
        /* Three facts, not one.
           The price. **Who pays it** — all of them when they tie, because "$1.00 · TG_Lion"
           over a country three buyers pay $1.00 for reads as a decision that was made, when
           in fact the choice is free. And the **next best**, which is what the country is
           still worth if the winner fills up — the question a page showing one number cannot
           answer at all. */
        const tie = entry.tied.length > 1;
        const next = entry.runnersUp;
        const nextTie = next.length > 1;
        /* Two lines: what it is worth now, and what it is worth if that buyer fills up.

           This has been one line and it has been three. Three — money, winner, runner-up, each
           on its own — set the height of *every* row to eighty-three pixels, so fourteen
           accounts showed seven and the operator scrolled a page that had room for all of them
           (§182); one line answered *what is this worth* and could not answer *and then?* at
           all, which left the second-best price on a hover nobody opens while scanning a
           column. Two is the shape that answers both: the money and its buyers share a line,
           and the next price sits under it in smaller, fainter type, drawn only when there
           **is** one. A country with a single buyer stays one line high.

           **A tie is named on both lines.** Every buyer at that price, `·`-joined, with an `=`
           after them — because "$1.00 · New one" over a country three buyers pay $1.00 for
           prints a decision that was never made, and that is as true of second place as of
           first. */
        const names = (offers: Offer[]) => offers.map((offer) => offer.name).join(" · ");
        return (
          <Tooltip tip={[
              tie
                ? `${entry.tied.length} buyers pay ${money(entry.cents)} here — the choice is free: ${names(entry.tied)}`
                : `${entry.name} pays ${money(entry.cents)}`,
              next.length === 0
                ? "No other buyer publishes a price for this country."
                : nextTie
                  ? `Next best, if that buyer fills up: ${next.length} buyers pay ${money(next[0].cents)} — ${names(next)}`
                  : `Next best, if that buyer fills up: ${next[0].name} pays ${money(next[0].cents)}`,
            ]
              .filter(Boolean)
              .join("\n")}>
            <span
              className="flex flex-col items-end leading-tight"
            >
              <span className="flex items-baseline gap-1.5">
                <span
                  className={cx(
                    "font-mono tabular-nums",
                    row.availability === "sellable" ? "font-semibold text-good" : "text-muted",
                  )}
                >
                  {money(entry.cents)}
                </span>
                <span className="min-w-0 truncate text-xs text-faint">
                  {names(entry.tied)}
                  {tie && <span className="ml-1 text-accent">=</span>}
                </span>
              </span>
              {next.length > 0 && (
                <span className="flex items-baseline gap-1 text-2xs text-faint">
                  <span>then</span>
                  <span className="font-mono tabular-nums">{money(next[0].cents)}</span>
                  <span className="min-w-0 truncate">
                    {names(next)}
                    {nextTie && <span className="ml-1 text-accent">=</span>}
                  </span>
                </span>
              )}
            </span>
          </Tooltip>
        );
      },
    },
  ];


  /* **When this number reached us**, and on which delivery.
   *
   * The other half of the old `dates` column, and the operator put it here rather than beside
   * *Registered*: the left of this table is what a number *is* — how old, which country, what
   * state, can it go — and that is the run of columns read while deciding what to sell. When
   * it arrived is a question asked afterwards, and usually about a batch rather than a row
   * ("that whole delivery is dead"), so it sits after the money with the note beside it.
   *
   * The import number is on the hover rather than in the cell. It is already printed under the
   * country in the **Number** column, which is `required` and therefore never off screen
   * (§185), and printing `#12` twice on one row buys nothing. */
  const importedColumn: Column<AccountSummary> = {
    key: "imported",
    header: "Imported",
    /* 122px: the same line without a stamp under it, and these dates are the recent ones. */
    width: "122px",
    sortable: true,
    serverSort: true,
    filter: "multi",
    filterLabel: "Arrival & Batch",
    options: importedOptions,
    filterValue: (row) => {
      const tags: string[] = [];
      const days = (Date.now() - new Date(row.imported_at).getTime()) / 86_400_000;
      if (days < 1) tags.push("imp_today");
      else if (days < 3) tags.push("imp_3d");
      else if (days < 7) tags.push("imp_7d");
      else if (days < 30) tags.push("imp_30d");
      else tags.push("imp_older");
      if (row.import_id) tags.push(`batch_${row.import_id}`);
      return tags;
    },
    value: (row) => row.imported_at,
    render: (row) => <StampLine what="Imported" at={row.imported_at} batch={row.import_id} />,
  };

  /* A short note, written where the operator is looking.
   *
   * `PATCH /accounts/{phone}` has taken `notes` since P0 and the column has always existed;
   * what it never had was a place on a *list*. A note is worth writing precisely when you are
   * looking at forty rows and one of them needs remembering — and until §144 that meant
   * opening a drawer per account, after which it meant nothing at all.
   *
   * Two or three words, in place, saved on blur or Enter. Escape puts it back. */
  const noteColumn: Column<AccountSummary> = {
    key: "notes",
    header: "Note",
    /* **Fixed, and the note wraps inside it.** The notes here are sentences now — a run files
       what the buyer said about each number (**D73**) and the cloud-password path files its
       own two lines — so at 150px they were cut off, and at 300px the column was wider than
       the operator wanted to give a field that is read occasionally and scanned past always.
       220px is about thirty characters a line: long enough that most notes take two, narrow
       enough that the columns either side of it stay on screen. Length is answered by height,
       not by width — the cell wraps, the row grows, and nothing is hidden.

       The cell carries the same number as a `max-width` of its own, because the table sets
       `width` and `minWidth` but no maximum: in an auto-layout table `width` is a suggestion,
       and one long note would otherwise widen the column for all fifty rows. */
    width: `${NOTE_WIDTH}px`,
    filter: "multi",
    filterLabel: "Notes",
    options: noteOptions,
    filterValue: (row) => {
      const tags: string[] = [];
      if (row.notes && row.notes.trim()) {
        tags.push("has_note");
        if (row.notes.toLowerCase().includes("buyer")) tags.push("note_buyer");
        if (row.notes.toLowerCase().includes("password") || row.notes.toLowerCase().includes("2fa")) tags.push("note_2fa");
      } else {
        tags.push("no_note");
      }
      return tags;
    },
    value: (row) => row.notes ?? "",
    render: (row) => <NoteCell phone={row.phone} note={row.notes} />,
  };

  /* The sale that ended the account, for the Sold tab only — in the Sales page's own words
     and order (D66, §171): Buyer · Quoted · Paid · Verified · Sold · Window · Buyer said.

     **Sold moved left, next to Verified**, at the operator's request (2026-09-10). The three
     columns after the money are one question read in order: what state is it in, when did it
     start, how much of the buyer's clock is left, and what the buyer said about it. With
     *Sold* at the far right the clock and the moment it started were four columns apart, so
     "17h 39m left" could not be turned into a time of day without crossing the table. It read
     Buyer · Quoted · Paid · Verified · Window · Source · Sold, and before that
     Buyer · Price · Paid · How · Sold, with *Paid* a state (paid / waiting / blocked / refused)
     where the Sales page's *Paid* is money and its state is *Verified* (verified / pending /
     blocked / refused); it had no quote, so a sale paid under quote looked like any other, and
     no window, so a sale past the buyer's clock read *waiting* for ever. Everything here comes
     off the `sales` row the API joins; nothing is inferred, and an account with no sale row
     simply draws nothing. */
  const soldColumns: Column<AccountSummary>[] = [
    {
      key: "sold_by",
      header: "Account",
      title:
        "Which of your own connected accounts sold this number — the accounts on Connects. This screen has no account picker, so the row is the only place it can be read.",
      width: "124px",
      sortable: true,
      filter: "multi",
      filterLabel: "Connected Account",
      options: soldByOptions,
      filterValue: (row) => (row.sold_by ? [row.sold_by] : []),
      value: (row) => row.sold_by ?? "",
      render: (row) =>
        row.sold_by ? (
          // Same cell as the Sales page's, for the same reason §171 gives: one sale, one
          // vocabulary, whichever screen it is drawn on.
          <Tooltip tip={row.sold_by_masked ?? undefined}>
            <span className="text-muted">
              {row.sold_by}
            </span>
          </Tooltip>
        ) : (
          <Tooltip tip="Not traceable to an account">
            <span className="text-faint">
              —
            </span>
          </Tooltip>
        ),
    },
    {
      key: "sold_to",
      header: "Buyer",
      width: "116px",
      sortable: true,
      filter: "multi",
      filterLabel: "Buyer",
      options: soldToOptions,
      filterValue: (row) => (row.sold_to ? [buyerName(row.sold_to)] : []),
      value: (row) => (row.sold_to ? buyerName(row.sold_to) : ""),
      render: (row) =>
        row.sold_to ? (
          <span className="text-muted">{buyerName(row.sold_to)}</span>
        ) : (
          <span className="text-faint">—</span>
        ),
    },
    {
      key: "sold_quoted",
      header: "Quoted",
      title: "What the buyer advertised when the sale was made.",
      width: "82px",
      align: "right",
      sortable: true,
      filter: "multi",
      filterLabel: "Quote Tier",
      options: soldQuotedOptions,
      filterValue: (row) => {
        if (row.sold_quoted_cents === null || row.sold_quoted_cents === undefined) return ["unquoted"];
        if (row.sold_quoted_cents >= 150) return ["high"];
        if (row.sold_quoted_cents >= 80) return ["mid"];
        return ["low"];
      },
      value: (row) => row.sold_quoted_cents ?? 0,
      total: (shown) => money(shown.reduce((sum, row) => sum + (row.sold_quoted_cents ?? 0), 0)),
      render: (row) =>
        row.sold_quoted_cents !== null ? (
          <span className="font-mono tabular-nums text-muted">{money(row.sold_quoted_cents)}</span>
        ) : (
          <span className="text-faint">—</span>
        ),
    },
    {
      key: "sold_price",
      header: "Paid",
      width: "82px",
      align: "right",
      sortable: true,
      filter: "multi",
      filterLabel: "Paid Price Tier",
      options: soldPriceOptions,
      filterValue: (row) => {
        const tags: string[] = [];
        if (row.sold_unpriced) {
          tags.push("unpriced");
        } else {
          const cents = row.sold_price_cents ?? 0;
          if (cents >= 150) tags.push("high");
          else if (cents >= 80) tags.push("mid");
          else tags.push("low");
        }
        if (underQuote(saleOf(row))) tags.push("underquote");
        return tags;
      },
      value: (row) => row.sold_price_cents ?? 0,
      total: (shown) =>
        money(shown.reduce((sum, row) => sum + (row.sold_unpriced ? 0 : (row.sold_price_cents ?? 0)), 0)),
      render: (row) =>
        // "Nothing was said" is not "nothing was paid" — the same distinction the Sales page
        // draws, in the same words, because it is the same rows underneath. Amber when the
        // buyer credited less than it quoted, as the Sales page paints it.
        row.sold_unpriced ? (
          <NotStated />
        ) : (
          <span
            className={cx(
              "font-medium font-mono tabular-nums",
              underQuote(saleOf(row)) ? "text-warn" : "text-ink",
            )}
          >
            {money(row.sold_price_cents ?? 0)}
          </span>
        ),
    },
    {
      key: "sold_paid",
      header: "Verified",
      title: "Has the buyer confirmed the money? Until it does, a price is a promise.",
      width: "96px",
      sortable: true,
      filter: "multi",
      filterLabel: "Payment Verification",
      options: soldVerifiedOptions,
      filterValue: (row) => {
        const word = verifiedWord(saleOf(row));
        return word ? [word] : [];
      },
      value: (row) => verifiedWord(saleOf(row)),
      render: (row) => <VerifiedPill sale={saleOf(row)} size="sm" />,
    },
    {
      key: "sold_when",
      header: "Sold",
      width: "168px",
      sortable: true,
      // Ordered by the server, over the whole filtered set, rather than in the browser over
      // one page of it: `SERVER_SORT` maps this to `?sort=sold_at`. The `value` stays — the
      // column's filter and its CSV still read it.
      serverSort: true,
      filter: "multi",
      filterLabel: "Sale Date",
      options: soldWhenOptions,
      filterValue: (row) => {
        if (!row.sold_at) return [];
        const days = (Date.now() - new Date(row.sold_at).getTime()) / 86_400_000;
        if (days < 1) return ["today"];
        if (days < 3) return ["3d"];
        if (days < 7) return ["7d"];
        if (days < 30) return ["30d"];
        return ["older"];
      },
      value: (row) => row.sold_at ?? "",
      render: (row) =>
        row.sold_at ? <WhenCell value={row.sold_at} /> : <span className="text-faint">—</span>,
    },
    {
      key: "sold_window",
      header: "Window",
      title:
        "How long the buyer said it would take, and how much of it has gone. Money inside the window is not yours yet; a sale still waiting after it has run out is the one to chase. A verified or refused sale shows when it ended.",
      width: "124px",
      sortable: true,
      filter: "multi",
      filterLabel: "Buyer Window",
      options: soldWindowOptions,
      filterValue: (row) => {
        if (!row.sold_at) return [];
        const sale = saleOf(row);
        if (sale.verified_at || sale.rejected_at || sale.blocked_at) return ["closed"];
        if (sale.verification_deadline_at) {
          return new Date(sale.verification_deadline_at).getTime() > Date.now() ? ["open"] : ["overdue"];
        }
        return ["nowindow"];
      },
      value: (row) => windowSort(saleOf(row)),
      render: (row) =>
        row.sold_at ? <Window sale={saleOf(row)} /> : <span className="text-faint">—</span>,
    },
    {
      key: "sold_how",
      // The same cell the Sales page draws, for the same reason **D66** gives: one sale, one
      // vocabulary, whichever screen it is read on. The buyer's own word leads, the provenance
      // sits under it, and the sentence they were shortened from is on the hover.
      header: "Buyer said",
      title:
        "The buyer's own words about this number — its confirmation, or its refusal once there is one — and how the sale reached the books.",
      width: "128px",
      sortable: true,
      filter: "multi",
      filterLabel: "Buyer Feedback & Method",
      options: soldHowOptions,
      filterValue: (row) => {
        const tags: string[] = [];
        const said = saidWord(row.sold_said);
        const source = sourceWord(row.sold_source);
        if (said) tags.push(said);
        if (source) tags.push(source);
        return tags;
      },
      value: (row) => saidWord(row.sold_said) || sourceWord(row.sold_source),
      render: (row) => <SaidCell said={row.sold_said} source={row.sold_source} />,
    },
  ];

  /* Sold swaps the three stock columns for the five sale ones. Number, Country, Status and the
     dates stay: they answer "which account was this" and "how long did we hold it", which are
     as worth knowing after a sale as before one.

     **No Note on Sold**, at the operator's request (2026-09-10). A note is for an account you
     still hold and still have to decide something about — that is why the column exists on a
     list at all (§144). On a row that has already left it is one more column between the money
     and the buyer's own word, and on the operator's own screen every one of them was a dash.
     Nothing is lost: `notes` is still on the row, still editable from the account drawer, and
     still in the CSV. */
  /* *Imported* rides in the slot *Worth* vacates on the Sold tab, so it keeps the same place
     in the reading order on both: everything about the number, then everything about the
     sale. */
  const columns = viewingSold
    ? [
        ...baseColumns.filter((column) => !["ready", "health", "worth"].includes(column.key)),
        importedColumn,
        ...soldColumns,
      ]
    : [...baseColumns, importedColumn, noteColumn];

  /* What the rows on this page come to, for the footer.


  /* An account is sellable by hand unless selling it again would be a mistake.
     `offered` was missing from this list: an account already in flight through a run could
     be sold a second time by hand, which books two sales for one number and signs out a
     session the run still believes it owns. `sold` and `quarantined` were already excluded;
     `unverified` is allowed on purpose — proving it is what the sale itself does. */
  const NOT_SELLABLE_BY_HAND = ["sold", "quarantined", "offered"];
  /* …except when *we* are the ones offering it. Since the hand-sale reservation (D45) an open
     drawer makes the account `offered`, so this rule — written against a run mid-conversation —
     also disabled the operator's own unfinished sale, and a drawer closed by closing the tab
     could not be reopened until the reaper ran. `hand_sale_offer_id` is the difference. */
  const canSellByHand = (row: AccountSummary) =>
    !NOT_SELLABLE_BY_HAND.includes(row.availability) || row.hand_sale_offer_id !== null;

  /* The other two console actions, as rules rather than as conditions written twice.
     The row menu stated both inline; the selection bar has to ask the same questions to know
     which of the ticked rows an action can even reach, and a rule spelled out in two places
     is a rule that drifts. Each is the server's own guard said early — the batch refuses the
     same numbers by name, this only stops offering an action that would be all refusals. */
  /* Two more rows the server now refuses at the door (§258), asked here for the same reason:
     one filed **frozen**, whose sign-out and every clearing step Telegram refuses — the menus
     went on offering both, and a clear on one used to end as *incomplete* and nothing more —
     and one with **no API credentials**, which nothing can dial at all. */
  const isFrozen = (row: AccountSummary) => row.disposition === "frozen";
  const canEndSessions = (row: AccountSummary) =>
    row.availability !== "sold" &&
    !!(row.other_sessions ?? 0) &&
    !row.sessions_endable_at &&
    !isFrozen(row) &&
    row.dialable;
  const canClearAll = (row: AccountSummary) =>
    row.availability !== "sold" && row.availability !== "offered" && !isFrozen(row) && row.dialable;
  /** Verify, a fresh exit, a typed exit. A new exit is written before the verify takes the
   *  account's lease, so none is pointed at a number mid-offer (§258). */
  const canDial = (row: AccountSummary) =>
    row.availability !== "sold" && row.availability !== "offered" && row.dialable;
  const canVerify = (row: AccountSummary) => row.availability !== "sold" && row.dialable;
  /** Why a Telegram act is not on offer for this row — the server's own sentences, shortened. */
  const refusedBecause = (row: AccountSummary): string | null =>
    isFrozen(row)
      ? "Filed as frozen — Telegram refuses this on a frozen account. Put it back to sellable first if the freeze has lifted."
      : !row.dialable
        ? "No API credentials in its sidecar — nothing can dial this account."
        : null;

  /* The state tabs. Still hoisted out of the table's props: they were shared with a second
     table (*Refused*) until **D69** folded that population into the **Dead** tab, and the shape
     is worth keeping — the bar is one thing, and the table under it may not always be. */
  const quickTabs = {
            value: readyOnly
              ? "ready"
              : twofaWaiting
                ? TWOFA_WAITING
                : activeDisposition.length === 1
                ? activeDisposition[0]
                : undispositioned
                  ? "quarantined"
                  : activeAvailability.length === 1
                    ? activeAvailability[0]
                    : activeAvailability.length || activeDisposition.length
                      ? "multi"
                      : "",
            onChange: (value: string) => setStateFilter(value),
            /* Left to right, the life of a number: what we have, what went, what died —
               and *All* last, because it is the escape hatch rather than the question
               (2026-09-10, at the operator's request). It led the bar for as long as the bar
               has existed, which put the one tab that answers nothing in the position the eye
               lands on first, and pushed the stock an operator actually opens this page for
               into second place behind a total. */
            options: [
              // **Active Stock** on the tab, **sellable** on the row.
              //
              // The same set said at two scales, and the two scales want two words. A tab is a
              // heading over a list and reads as a place — *Active Stock*, beside *Sold* and
              // *Dead*, which is a ledger: what we have, what went, what died. A stamp in the
              // Status column is an answer about one number, and there the answer is
              // *sellable* — the word the stored state, the URL and the API all use, so the
              // stamp says what a link carries.
              //
              // Neither is *Live*, which was the other candidate. The **Health** column two
              // cells right prints `ALIVE` and `DEAD` for a different axis entirely — whether
              // the credential still signs in — and **Dead** is a tab three along in this same
              // bar. A *Live* tab beside a *Dead* tab reads as that pair, and it is not: a
              // number whose session is `alive` can be sold, held, refused or set aside, and
              // the Dead tab is a *fate* rather than a liveness.
              //
              // One tab, not two. `Ready` and `Sellable` are different questions — a
              // sellable account with a dead exit is sellable and not ready, which is
              // exactly what this machine showed at 2 sellable / 0 ready earlier on
              // 2026-08-31 — but they answer the same *set* almost all the time, and two
              // tabs showing the same fifteen rows read as a mistake. The distinction
              // lives where it is actionable instead: the **Ready** column names each
              // row's blocker, and the header counts "N ready to sell". `?ready=true`
              // still works as a link and still shows a removable chip.
              { value: "sellable", label: "Active Stock", count: countForState(mix.sellable), tone: stampTone("sellable") },
              // Not a standing category. Imports are meant to produce accounts that sign
              // in, so in the ordinary case this is empty and the tab is not there.
              //
              // It cannot be removed outright, because under D41 this is also where an
              // account waits when Telegram could not be *reached* — a refusal removes the
              // row, but a network failure never does. With every exit rejecting on
              // 2026-08-31 all seven accounts sat here, and with no tab the operator would
              // have imported seven and seen "Sellable 0 · Ready 0" with nothing on screen
              // holding them. So it appears only when something is actually waiting, under
              // the name D41 and the import report both use.
              ...((mix.unverified ?? 0) > 0
                ? [{ value: "unverified", label: "Unverified", count: countForState(mix.unverified), tone: stampTone("unverified") }]
                : []),
              // **2FA Waiting** — one tab over two halves of one mechanism (**D59**), at the
              // operator's request on 2026-09-15.
              //
              // *2FA* (`locked_2fa`) is the problem: Telegram wants a cloud password nobody
              // here holds, so the number cannot be sold. *Waiting* (`disposition=waiting`) is
              // the way out: `account.resetPassword` running its seven days. One click in the
              // drawer moves a number from the first to the second — and with two tabs that
              // click made it disappear from the one being read and turn up under another,
              // further along the bar, which is the worklist splitting itself in half.
              //
              // The count is a sum because the two sets cannot overlap: `waiting` implies
              // `quarantined`, and `locked_2fa` is a different availability entirely. The
              // filter behind it has to be a server-side `or` for the same reason —
              // `?availability=locked_2fa&disposition=waiting` is an `and`, and matches nothing.
              ...((mix.locked_2fa ?? 0) + (dispo.waiting ?? 0) > 0
                ? [
                    {
                      value: TWOFA_WAITING,
                      label: "2FA Waiting",
                      count: countForState((mix.locked_2fa ?? 0) + (dispo.waiting ?? 0)),
                      tone: stampTone("locked_2fa"),
                    },
                  ]
                : []),
              // Held is reachable only from a tab now that the Status column's duplicate
              // filter is gone (§71 removed the standing Held tab and leaned on that filter;
              // this brings it back conditionally — present only when an account is held).
              ...((mix.held ?? 0) > 0
                ? [{ value: "held", label: "Held", count: countForState(mix.held), tone: stampTone("held") }]
                : []),
              ...((mix.offered ?? 0) > 0
                ? [{ value: "offered", label: "Offered", count: countForState(mix.offered), tone: stampTone("offered") }]
                : []),
              { value: "sold", label: "Sold", count: countForState(mix.sold), tone: stampTone("sold") },
              // The fate of stock that did not sell — the operator's own verdict, set from
              // the sell-by-hand drawer or a row action when a number could not be sold.
              // Each is a `quarantined` account carrying a `disposition`, so the tab filters
              // on that. Conditional like the niche states above: a bucket with nothing in
              // it is not a tab (§71). Ordered after Sold, as asked.
              ...FATE_TABS.flatMap((fate) =>
                (dispo[fate] ?? 0) > 0
                  ? [{ value: fate, label: FATE_LABEL[fate], count: countForState(dispo[fate]), tone: stampTone(fate) }]
                  : [],
              ),
              // What an operator set aside by hand *without* a stated fate. The fated ones —
              // including every number Telegram refused, which is filed as **Dead** since
              // **D69** — are counted under their own tabs above, so this is the remainder.
              ...(setAsideGeneric > 0
                ? [{ value: "quarantined", label: "Set aside", count: countForState(setAsideGeneric), tone: stampTone("quarantined") }]
                : []),
              ...(activeAvailability.length > 1 ? [{ value: "multi", label: `${activeAvailability.length} states` }] : []),
              // Last, and on purpose. It is the way back rather than a state — every other
              // tab here answers *where is this number in its life*, and this one answers
              // nothing. At the head of the bar it took the position the eye lands on first
              // and gave it to a total.
              { value: "", label: "All", count: stats.data?.total },
            ],
  };

  return (
    <Page>
      <PageHeader
        title="Inventory"
        tourId="inventory-header"
        lead={
          /* The way into the board, and the reason it is *here* rather than among the actions
             on the right: it is not something you do to this page, it is the state of another
             one. It appears only while something is selling, so the bar is quiet on the many
             days nothing is — and the count is on the button because "are they all still
             going?" is answered by a number, not by opening anything.
             Between "Start selling" and a run existing there is a gap (the API enqueues a
             task; the worker creates the run when it claims it), so this cannot be the only
             sign that a click worked — the banner below still covers that wait. */
          running.length > 0 ? (
            <Tooltip tip="Watch every selling workflow that is running right now, side by side">
              <button
                type="button"
                onClick={() => navigate("/runs")}
                className="press inline-flex h-[26px] items-center gap-1.5 rounded-full border border-accent-line bg-accent-soft pl-2 pr-2.5 text-sm font-medium text-accent hover:brightness-105"
              >
                <span className="h-[6px] w-[6px] animate-pulse rounded-full bg-current" />
                Live runs
                <span className="tabular-nums">{running.length}</span>
              </button>
            </Tooltip>
          ) : null
        }
        actions={
          <>
            {/* Every state, so the bar is the whole inventory rather than most of it —
                `offered` was missing, and `locked_2fa` was drawn as `held`, which is a
                different decision by a different person. A bar that does not add up to the
                total is worse than no bar. */}
            {stats.data && (
              <Tooltip tip="Every account by state">
                <div className="mr-1 hidden w-[140px] xl:block">
                  <MiniStack
                    parts={[
                      { label: "sellable", value: mix.sellable ?? 0, color: "var(--c-good)" },
                      { label: "unverified", value: mix.unverified ?? 0, color: "var(--c-neutral)" },
                      { label: "2FA", value: mix.locked_2fa ?? 0, color: "var(--c-accent)" },
                      { label: "held", value: mix.held ?? 0, color: "var(--c-warn)" },
                      { label: "offered", value: mix.offered ?? 0, color: "var(--c-info)" },
                      { label: "sold", value: mix.sold ?? 0, color: "var(--c-info)" },
                      { label: "set aside", value: mix.quarantined ?? 0, color: "var(--c-bad)" },
                    ]}
                  />
                </div>
              </Tooltip>
            )}
            {/* Its place is kept while the counts load, so the buttons beside it stay put. */}
            {!stats.data && (
              <div aria-hidden className="mr-1 hidden w-[140px] xl:block">
                <div className="h-[6px] w-full rounded-full shimmer" />
              </div>
            )}
            {unreachable !== undefined && unreachable > 0 && (
              <Button
                variant="primary"
                size="sm"
                onClick={() => freshExitAll.mutate()}
                loading={freshExitAll.isPending}
                disabled={!inventorySnapshot.canBulkAct}
                title="Give every unreachable account a fresh exit IP in its own country, then re-verify. A working one becomes sellable on its own. Acts on all of them, not just this page."
              >
                <Icon.Refresh size={12} {...ICON} />
                Fresh exit · {unreachable}
              </Button>
            )}
            <IconButton
              label="Refresh"
              onClick={refreshSnapshot}
              disabled={accounts.isFetching && stats.isFetching}
            >
              <Icon.Refresh
                size={14}
                {...ICON}
                className={accounts.isFetching || stats.isFetching ? "animate-spin" : undefined}
              />
            </IconButton>
          </>
        }
      />

      {snapshotNotice?.quiet && (
        <p role="status" className="sr-only">
          {snapshotNotice.message}
        </p>
      )}
      {snapshotNotice && !snapshotNotice.quiet && (
        <Banner
          tone={snapshotNotice.tone}
          icon={<Icon.Refresh size={13} {...ICON} />}
          action={
            ["error", "stale", "reconciling"].includes(inventorySnapshot.state) ? (
              <Button size="sm" variant="ghost" onClick={refreshSnapshot}>
                Refresh both
              </Button>
            ) : undefined
          }
        >
          {snapshotNotice.message}
        </Banner>
      )}

      {/* A row of chips listing every live run used to sit here. It was the same list the board
         now draws, in less room and with less of it: buyer, account, a fraction. Two lists of
         the same runs on one screen is one too many, and the one that had to go is the one
         that cost the table two lines of height on every page load. The button in the header
         replaces it — same information, one glance, and the whole board a click away. */}

      {watchSince !== null && consoleRunId === null && (
        <Banner
          tone="info"
          icon={<Icon.Clock size={13} {...ICON} />}
          action={
            <Button size="sm" variant="ghost" onClick={() => setWatchSince(null)}>
              Stop waiting
            </Button>
          }
          onDismiss={() => setWatchSince(null)}
        >
          Waiting for the worker to pick the run up
          {(health.data?.pending_tasks ?? 0) > 1
            ? ` — ${health.data?.pending_tasks} task(s) in the queue`
            : ""}
          . The console opens by itself the moment it starts.
        </Banner>
      )}

      {/* Ready for nobody.
          `readiness.py` asks seven questions about the account — credentials, exit, sign-in,
          other sessions, 2FA, country, a buyer paying for it — and none about whether this
          app can speak at all. With no connected account every one of them still answers
          *ready*, the rail badges the count, and the operator finds out at the confirmation
          modal. Said here instead, where the stock is, and the page ticks nothing while it
          stands. */}
      {inventorySnapshot.canBulkAct && readyRows.length > 0 && !canSell && (
        <Banner
          tone="warn"
          icon={<Icon.Alert size={13} {...ICON} />}
          action={
            <Button size="sm" variant="ghost" onClick={() => navigate("/profile")}>
              Connects
            </Button>
          }
        >
          {readyRows.length} account{readyRows.length === 1 ? " is" : "s are"} ready to sell and
          nothing is connected that could sell {readyRows.length === 1 ? "it" : "them"}. Connect
          a Telegram account first — it is the one that talks to the buyer.
        </Banner>
      )}

      {/* The unreachable ladder's one question (§260): a week of misses through fresh exits,
          put to a person once, with the evidence — where there used to be a hand-marked *dead*
          per account. The bell's notice opens it with `?review=unreachable`. */}
      <UnreachableReview />

      {/* 7-Day 2FA Reset Workflow Banner */}
      {twofaWaiting && (
        <Banner
          tone="warn"
          icon={<Icon.Clock size={14} {...ICON} />}
          action={
            <Button
              size="sm"
              variant="default"
              loading={bulk.isPending}
              disabled={!inventorySnapshot.canBulkAct || rows.length === 0}
              onClick={() => {
                const targetPhones = rows
                  .filter((r) => r.waiting_until === null)
                  .map((r) => r.phone);
                bulk.mutate({
                  action: "reset_2fa",
                  phones: targetPhones.length > 0 ? targetPhones : rows.map((r) => r.phone),
                });
              }}
              title="Automatically queue 7-day Telegram cloud password reset for locked accounts on this page"
            >
              <Icon.Refresh size={12} {...ICON} />
              Trigger 7-Day Reset ({rows.filter((r) => r.waiting_until === null).length || rows.length})
            </Button>
          }
        >
          <div className="text-xs leading-relaxed">
            <span className="font-semibold text-ink">Automated 7-Day 2FA Reset Workflow:</span>{" "}
            Telegram requires a mandatory 7-day cooldown on password resets. Accounts with active timers automatically count down; once the 7 days expire, the hourly background sweep wipes the password, re-verifies session liveness, and promotes them to Active Stock.
          </div>
        </Banner>
      )}

      {/* Frozen Account Recovery Workflow Banner */}
      {activeDisposition.includes("frozen") && (
        <Banner
          tone="info"
          icon={<Icon.Frozen size={16} {...ICON} />}
          action={
            <Button
              size="sm"
              variant="primary"
              loading={bulk.isPending}
              disabled={!inventorySnapshot.canBulkAct || rows.length === 0}
              onClick={() => {
                bulk.mutate({ action: "recover_frozen", phones: rows.map((r) => r.phone) });
              }}
              title="Clear frozen tag and re-verify session liveness to restore alive accounts to Active Stock"
            >
              <Icon.Verify size={12} {...ICON} />
              Recover to Active Stock ({rows.length})
            </Button>
          }
        >
          <div className="text-xs leading-relaxed">
            <span className="font-semibold text-ink">Automated Frozen Account Recovery Workflow:</span>{" "}
            These accounts were quarantined when registration triggered Telegram's temporary method freeze. Sessions verified as alive on MTProto can be recovered: one click clears the frozen tag and runs automated verification to immediately restore them to Active Stock.
          </div>
        </Banner>
      )}

      {/* Flush, and the panel gives up its frame with it.
          This page is one table filling the window, not a set of cards floating on the
          background — so the 12px gutter was a stripe of empty app colour between the table's
          own border and the rail, the topbar and the status strip, and a rounded corner
          against a straight edge reads as a misalignment rather than as breathing room. The
          radius, the outer border and the shadow go for the same reason: there is nothing
          left for them to separate this from. `@layer components` holds `.panel`, so these
          utilities win. */}
      <PageFill flush>
        <Panel fill bodyClassName="p-0" className="rounded-none border-0 shadow-none">
          {/* One table. There used to be two — a second one for *Refused*, the numbers Telegram
              would not accept, which under D41 had no account row to be a filter over. Since
              **D69** a refusal keeps the row and is set aside as **Dead**, so the question that
              screen answered is a tab on this one. */}
          <DataTable
            id="inventory"
            tourId="inventory-table"
            rows={rows}
            columns={columns}
            getKey={(row) => row.phone}
            rowLabel={(row) => row.phone_masked}
            slStart={(page - 1) * pageSize}
            /* No Σ row. It sat immediately under the last row, which on a one-account tab is
               the middle of an empty table — the operator pointed at a figure floating in
               white space and asked for it in the footer, which is the one strip that is
               always in the same place (§218). Its columns still declare `total`; nothing
               draws them here. */
            keyboard
            /* Rows-per-page lives in **View** now, under *Rows*, beside the other two row
               settings. It came off the footer with the count, and losing it would have left
               `?size=` reachable only by typing a URL. */
            pageSize={pageSize}
            onPageSize={(next) => {
              const search = new URLSearchParams(params);
              search.set("size", String(next));
              search.delete("page");
              setParams(search, { replace: true });
            }}
            search={params.get("q") ?? ""}
            onSearchChange={(value) => patch("q", value || null)}
            /* The name is named here because the search now looks at it (§214). It read
               *Number or username* while the server read those two fields and not the name —
               the one the row stopped showing in §185, and the one most of this stock
               actually has. A placeholder naming a field the query ignores is a search box
               that reads as broken; one that omits a field the query does search is a search
               nobody tries. */
            searchPlaceholder="Number, name or username"
            /* A count that matches what clicking it shows.

               Two of these used to lie. "Held" counted `held + locked_2fa` but filtered on
               `held` alone, so the badge said 2 and the tab showed 1; "Dead" added
               `mix.banned`, and `banned` is a *liveness* that can never appear in the
               availability map, so that term was always zero. `offered` had no tab at all,
               so an account mid-sale was invisible everywhere except All.

               `Ready` leads because it is the question the operator opens this page to ask.
               It is not an availability — a sellable account with a dead exit is still
               sellable — so it rides in its own URL parameter. The niche states appear only
               when they hold something, which keeps the bar short without ever hiding a
               non-zero state.

               `Held` has no tab (removed on the operator's instruction, 2026-08-31). Holding
               is still an action in each row's menu, and `held` is still one of the Status
               column filter's options, so a held account is found there rather than here. */
            quick={quickTabs}
            extraChips={extraChips}
            onClearAll={() => setParams(new URLSearchParams(), { replace: true })}
            /* What the ticks have in common, beside the count that states them — so the bar
               says what is about to be acted on rather than only how much of it there is.
               It stops being a claim the moment it stops being true: tick a blocked row and
               the note counts that instead.
               (This used to open by explaining that the page ticks the ready rows on arrival
               and that the bar therefore appears untouched. It does not, and has not since
               2026-09-07 — the second copy of the same stale claim, both fixed in §214.) */
            selectionNote={(chosen) => {
              const notReady = rows.filter((row) => chosen.has(row.phone) && !row.ready).length;
              if (notReady > 0)
                return (
                  <span className="text-sm text-warn">
                    {notReady} cannot be sold yet
                  </span>
                );
              return <span className="text-sm text-muted">ready to sell</span>;
            }}
            /* Two actions, because this bar is where a sale starts. *Fresh exit* came off it
               by request — it is a repair, not a step in selling, and it is still on each
               row's `…` menu and on the header button that acts on every unreachable account
               at once. Hold, Release and Copy stay in that menu too. */
            /* Two buttons and a menu.
             *
             * *Verify* and *Sell* stay as buttons because this bar is where a sale starts.
             * Everything else an operator does to a **set** of accounts lived only on the
             * per-row `…` menu, so moving twelve numbers to *Frozen or banned* was twelve
             * menus — the ticking was already done and then thrown away. The menu below is
             * the same actions over the selection, in the same order and the same words as
             * the row menu, so there is one vocabulary rather than two.
             *
             * Hold, Release and the fates are all reversible and make no Telegram call. The
             * three that reach Telegram — a fresh exit, a typed exit, the other devices — only
             * queue a task per account, and *Clear all data* is destructive **there** and never
             * to the credential.
             *
             * The one irreversible action in this page is *Sign out*, and it is here in exactly
             * one form: **finishing a sale that never finished**. That runs through settlement's
             * own door — the run's confirm token over that exact number, the hash-verified
             * archive, the safety window (**D48**) — and it is guarded by the phrase typed out,
             * because a list is not read the way a single number in a dialog is. There is still
             * no bulk sign-out of stock that has not sold, and there should not be: that
             * sign-out *is* the sale, so the item beside it opens the sale instead. */
            selectionActions={(chosen) => (
              <>
                {(() => {
                  /* Only the rows a verify can reach: a sold one is terminal and one with no
                     credentials cannot be dialled — both used to be queued and come back three
                     failed attempts later (§258). */
                  const verifiable = rows
                    .filter((row) => chosen.has(row.phone) && canVerify(row))
                    .map((row) => row.phone);
                  return (
                    <Button
                      size="sm"
                      onClick={() => bulk.mutate({ action: "verify", phones: verifiable })}
                      loading={bulk.isPending}
                      disabled={!verifiable.length || !inventorySnapshot.canBulkAct}
                      title={
                        !inventorySnapshot.canBulkAct
                          ? SNAPSHOT_PAUSED
                          : verifiable.length
                            ? undefined
                            : "None of these can be verified — sold, or no API credentials to dial with."
                      }
                    >
                      <Icon.Verify size={12} {...ICON} />
                      Verify
                    </Button>
                  );
                })()}
                <Button
                  size="sm"
                  variant="primary"
                  onClick={() => setSellingBatch([...chosen])}
                  disabled={!inventorySnapshot.canBulkAct}
                  title={inventorySnapshot.canBulkAct ? undefined : SNAPSHOT_PAUSED}
                >
                  <Icon.Sell size={12} {...ICON} />
                  Sell
                </Button>
                {twofaWaiting && (
                  <Button
                    size="sm"
                    variant="default"
                    onClick={() => bulk.mutate({ action: "reset_2fa", phones: [...chosen] })}
                    loading={bulk.isPending}
                    disabled={!inventorySnapshot.canBulkAct}
                    title="Queue 7-day Telegram cloud password reset for selected accounts"
                  >
                    <Icon.Refresh size={12} {...ICON} />
                    7-Day 2FA Reset
                  </Button>
                )}
                {activeDisposition.includes("frozen") && (
                  <Button
                    size="sm"
                    variant="primary"
                    onClick={() => bulk.mutate({ action: "recover_frozen", phones: [...chosen] })}
                    loading={bulk.isPending}
                    disabled={!inventorySnapshot.canBulkAct}
                    title="Recover selected frozen accounts to Active Stock"
                  >
                    <Icon.Verify size={12} {...ICON} />
                    Recover Stock
                  </Button>
                )}
                <Dropdown
                  width={230}
                  align="right"
                  // The selection bar floats near the bottom of the table, so a menu opening
                  // downward opens off the end of the window.
                  side="top"
                  trigger={({ open, toggle }) => (
                    <Button
                      size="sm"
                      variant={open ? "soft" : "default"}
                      onClick={toggle}
                      loading={bulk.isPending}
                      disabled={!inventorySnapshot.canBulkAct}
                      title={inventorySnapshot.canBulkAct ? undefined : SNAPSHOT_PAUSED}
                    >
                      <Icon.More size={12} {...ICON} />
                      More
                    </Button>
                  )}
                >
                  {(close) => {
                    const phones = [...chosen];
                    const run = (action: BulkActionKind) => () => {
                      close();
                      bulk.mutate({ action, phones });
                    };
                    /* Which of the ticked rows each action can actually reach. A sold account
                       is nobody's to dial, clear or sign out; an `offered` one is mid-sentence
                       with a buyer; and *Sign other devices out* has nothing to do on an
                       account with no other device, or one Telegram is still making us wait a
                       day for. Asked here so an item that would be all refusals is offered
                       greyed out with the reason on it, rather than run and reported back as a
                       row of skips. */
                    const picked = rows.filter((row) => chosen.has(row.phone));
                    const dialable = picked.filter(canDial);
                    const clearable = picked.filter(canClearAll);
                    const withDevices = picked.filter(canEndSessions);
                    const byHand = picked.filter(canSellByHand);
                    const unfinished = picked.filter(
                      (row) => row.sold_offer_id !== null && !row.sold_signed_out,
                    );
                    return (
                      <div className="py-1">
                        <MenuLabel>{plural(phones.length, "account")}</MenuLabel>
                        <MenuItem
                          icon={<Icon.Refresh size={13} {...ICON} />}
                          disabled={!dialable.length}
                          title={
                            dialable.length
                              ? `A new exit IP in each account's own country, then a re-verify — ${plural(dialable.length, "account")}.`
                              : "None of these can take a new exit — sold, mid-offer, or no API credentials to dial with."
                          }
                          onClick={() => {
                            close();
                            bulk.mutate({
                              action: "refresh_exit",
                              phones: dialable.map((row) => row.phone),
                            });
                          }}
                        >
                          Try a fresh exit
                        </MenuItem>
                        {/* The registrator console's own *Sign out other devices*, over the
                            selection. It is the session we do **not** own that stops a buyer
                            paying, and it is done before the hand-over rather than after
                            (**D57**) — which is precisely the moment a whole batch is ticked. */}
                        <MenuItem
                          icon={<Icon.LogOut size={13} {...ICON} />}
                          disabled={!withDevices.length}
                          title={
                            withDevices.length
                              ? `Every other device signed out of ${plural(withDevices.length, "account")}. Ours keeps working.`
                              : "None of these can do it now — no other device to sign out, Telegram still holding the day it makes a new session wait, filed as frozen, or no API credentials to dial with."
                          }
                          onClick={() => {
                            close();
                            bulk.mutate({
                              action: "end_sessions",
                              phones: withDevices.map((row) => row.phone),
                            });
                          }}
                        >
                          Sign other devices out
                        </MenuItem>
                        {/* One typed line for all of them. *Try a fresh exit* above composes a
                            new kookeey session per account and is the right answer nine times
                            in ten; this is the answer when the pool itself is down and a
                            provider has just handed over a host and a port. The dialog says
                            what sharing one address costs before it saves. */}
                        <MenuItem
                          icon={<Icon.Link size={13} {...ICON} />}
                          disabled={!dialable.length}
                          title="Point every ticked account at one exit line — host:port, or host:port:user:pass."
                          onClick={() => {
                            close();
                            setChangingExit(dialable.map((row) => row.phone));
                          }}
                        >
                          Change proxy…
                        </MenuItem>

                        <MenuDivider />
                        <MenuLabel>Clear them</MenuLabel>
                        {/* Destructive **at Telegram** and not here — every account is wiped
                            back to what a fresh signup looks like, stays signed in, and is as
                            sellable afterwards as before. The dialog asks for the word typed
                            out, over one account and over twelve. */}
                        <MenuItem
                          icon={<Icon.Alert size={13} {...ICON} />}
                          tone="danger"
                          disabled={!clearable.length}
                          title={
                            clearable.length
                              ? "Photos, name, username, contacts, chats, drafts, block list and every other device — at Telegram. They stay signed in."
                              : "None of the ticked accounts can be cleared — sold, being offered to a buyer, filed as frozen, or no API credentials to dial with."
                          }
                          onClick={() => {
                            close();
                            setClearingAll(clearable.map((row) => row.phone));
                          }}
                        >
                          Clear all data
                        </MenuItem>

                        <MenuDivider />
                        <MenuLabel>Move them</MenuLabel>
                        <MenuItem
                          icon={<Icon.Pin size={13} {...ICON} />}
                          title="Out of every run until released. Nothing is destroyed."
                          onClick={run("hold")}
                        >
                          Hold back
                        </MenuItem>
                        <MenuItem
                          icon={<Icon.Play size={13} {...ICON} />}
                          title="Back into the pool. A verified account becomes sellable again."
                          onClick={run("release")}
                        >
                          Put back to sellable
                        </MenuItem>
                        <MenuItem
                          icon={<Icon.Refresh size={13} {...ICON} />}
                          title="Queue 7-day Telegram cloud password reset. Accounts wait in 2FA Waiting and return to Active Stock upon expiry."
                          onClick={run("reset_2fa")}
                        >
                          Trigger 7-Day 2FA Reset
                        </MenuItem>
                        <MenuItem
                          icon={<Icon.Verify size={13} {...ICON} />}
                          title="Clear frozen disposition tag and run verification to return alive accounts to Active Stock."
                          onClick={run("recover_frozen")}
                        >
                          Recover Frozen to Active Stock
                        </MenuItem>
                        {FATE_OPTIONS.map((fate) => (
                          <MenuItem
                            key={fate.key}
                            icon={<Icon.Alert size={13} {...ICON} />}
                            title={fate.blurb}
                            onClick={run(fate.key)}
                          >
                            {fate.label}
                          </MenuItem>
                        ))}

                        {/* *Sign out* — the console's fourth button, and the one place this
                            menu cannot simply copy it.
                            There, sign-out is a bare `log_out` that files the pair under
                            `sold` with no price and no buyer. Here a credential is destroyed
                            by exactly one thing — settlement, for an account a confirmation
                            token names, after the sale row is written (**B7**, **I3**) — so
                            there are two honest bulk forms of it and no third. On stock that
                            has not sold, it opens the sale these numbers would be sold
                            through. On sales whose sign-out never completed, it re-runs that
                            one door, which is the only case where a batch really does revoke
                            credentials — hence the phrase typed out on its confirmation. */}
                        {(byHand.length > 0 || unfinished.length > 0) && (
                          <>
                            <MenuDivider />
                            <MenuLabel>Finish the sale</MenuLabel>
                            {byHand.length > 0 && (
                              <MenuItem
                                icon={<Icon.Lock size={13} {...ICON} />}
                                title="A sign-out here is the sale: record what the buyer paid, and settlement archives and revokes each session."
                                onClick={() => {
                                  close();
                                  setSellingBatch(byHand.map((row) => row.phone));
                                }}
                              >
                                Sign out (record the sale)
                              </MenuItem>
                            )}
                            {unfinished.length > 0 && (
                              <MenuItem
                                icon={<Icon.Lock size={13} {...ICON} />}
                                tone="danger"
                                title="Sign these sold accounts out and delete their credentials — the step each of those sales never completed. It cannot be undone."
                                onClick={() => {
                                  close();
                                  setSigningOutMany(unfinished);
                                }}
                              >
                                Sign out {plural(unfinished.length, "sold account")}
                              </MenuItem>
                            )}
                          </>
                        )}
                      </div>
                    );
                  }}
                </Dropdown>
              </>
            )}
            actions={(row) => (
              /* No copy button here. The Number column already carries one (it fades in on
                 hover, `PhoneCell copy`), and the hand-sale drawer opens on a big *Copy number*
                 of its own — a third door to the same clipboard was spending width the real
                 actions need. */
              <>
                <IconButton
                  size="sm"
                  label={
                    row.hand_sale_offer_id !== null
                      ? "Back to the hand-sale you have open on this number"
                      : canSellByHand(row)
                        ? "Sell by hand — copy, get the login code, record"
                        : row.availability === "offered"
                          ? "A run is offering this to a buyer"
                          : "Sold or quarantined"
                  }
                  disabled={!canSellByHand(row)}
                  onClick={() => setSelling(row)}
                  className="text-accent hover:bg-accent-soft"
                >
                  <Icon.SellByHand size={14} {...ICON} />
                </IconButton>
                <Dropdown
                  width={220}
                  trigger={({ open, toggle }) => (
                    <IconButton size="sm" label="More" active={open} onClick={toggle}>
                      <Icon.More size={14} {...ICON} />
                    </IconButton>
                  )}
                >
                  {(close) => (
                    /* Grouped, and in the drawer's own words.
                     *
                     * It was a flat list of eleven items with one divider: *Open details* next
                     * to *Move to Deleted*, six near-identical fates at the bottom, and nothing
                     * saying that it holds four different kinds of decision. The headings are
                     * those four questions — sell it, check it, move it, finish the sale — and
                     * the fates are the **drawer's five**, imported rather than re-listed, so
                     * one account offers the same choices wherever the operator reaches it.
                     * (Six became five when Frozen/Banned and Dead/Deleted were merged at the
                     * operator's request; this menu had never caught up.)
                     *
                     * **Four items came back off it on the operator's instruction**, and each
                     * one has a nearer door than this menu:
                     *
                     *   *Open details* — the row itself opens the drawer, on any cell.
                     *   *Sell by hand* — the button to the left of this `…`, always visible.
                     *   *Verify now* — the selection bar's *Verify*, over the ticked rows.
                     *   *Try a fresh exit* — the header button does every unreachable account
                     *   at once, and the selection bar's ⋯ does the ticked ones.
                     *
                     * What is left is what this menu is *for*: the things that are only about
                     * this one number, and cannot be got at from anywhere else on the page. */
                    <div className="py-1">
                      <MenuLabel>Sell it</MenuLabel>
                      <MenuItem
                        icon={<Icon.Otp size={13} {...ICON} />}
                        disabled={!canSellByHand(row)}
                        onClick={() => {
                          close();
                          setSelling(row);
                        }}
                      >
                        Get the login code
                      </MenuItem>

                      <MenuDivider />
                      <MenuLabel>Check it</MenuLabel>
                      <MenuItem
                        icon={<Icon.LogOut size={13} {...ICON} />}
                        disabled={!canEndSessions(row)}
                        title={
                          refusedBecause(row) ??
                          (row.sessions_endable_at
                            ? `Telegram lets this session sign the others out from ${new Date(row.sessions_endable_at).toLocaleString()}`
                            : "Sign every other device out of this account, from its own connection. Done before a hand-over anyway (D57).")
                        }
                        onClick={() => {
                          close();
                          endSessionsOne.mutate(row.phone);
                        }}
                      >
                        Sign other devices out
                      </MenuItem>
                      {/* The operator's own line, as opposed to a fresh one from the pool.
                          *Try a fresh exit* — the header button, and the selection bar's ⋯ —
                          composes a new kookeey session in the account's own country and is the
                          right answer nine times in ten; this is the answer when the pool itself
                          is down and a provider has just handed over a host and a port. Same
                          dialog as the drawer's Actions tab. */}
                      <MenuItem
                        icon={<Icon.Link size={13} {...ICON} />}
                        disabled={!canDial(row)}
                        title={
                          !row.dialable
                            ? "No API credentials in its sidecar — no exit makes this account dialable."
                            : row.availability === "offered"
                              ? "This account is being offered to a buyer right now; its exit stays until the offer ends."
                              : "Type the exit this account should dial through — host:port, or host:port:user:pass."
                        }
                        onClick={() => {
                          close();
                          setChangingExit([row.phone]);
                        }}
                      >
                        Change proxy…
                      </MenuItem>

                      <MenuDivider />
                      <MenuLabel>Clear it</MenuLabel>
                      {/* Destructive **at Telegram** and not here, which is the whole distinction
                          this item has to carry: the account is wiped back to what a fresh signup
                          looks like and stays signed in, as sellable as it was. It is the step the
                          operator used to leave the app to do. */}
                      <MenuItem
                        icon={<Icon.Alert size={13} {...ICON} />}
                        tone="danger"
                        disabled={!canClearAll(row)}
                        title={
                          row.availability === "sold"
                            ? "A sold account is not ours to clear."
                            : row.availability === "offered"
                              ? "This account is being offered to a buyer right now."
                              : (refusedBecause(row) ??
                                "Photos, name, username, contacts, chats, drafts, block list and every other device — at Telegram. It stays signed in.")
                        }
                        onClick={() => {
                          close();
                          setClearingAll([row.phone]);
                        }}
                      >
                        Clear all data
                      </MenuItem>

                      <MenuDivider />
                      <MenuLabel>Move it</MenuLabel>
                      {row.availability === "held" || row.availability === "quarantined" ? (
                        <MenuItem
                          icon={<Icon.Play size={13} {...ICON} />}
                          onClick={() => {
                            close();
                            bulk.mutate({ action: "release", phones: [row.phone] });
                          }}
                        >
                          {row.disposition ? "Put back to sellable" : "Release"}
                        </MenuItem>
                      ) : (
                        <MenuItem
                          icon={<Icon.Pin size={13} {...ICON} />}
                          disabled={row.availability === "sold"}
                          onClick={() => {
                            close();
                            bulk.mutate({ action: "hold", phones: [row.phone] });
                          }}
                        >
                          Hold back
                        </MenuItem>
                      )}
                      {/* Didn't sell? Record why — same fates as the sell-by-hand drawer.
                          A reversible re-label: it sets the account aside with a disposition
                          and makes no Telegram call, so Release above puts it back. Shown only
                          on rows that could still be sold, so a set-aside row is not offered
                          its own fate again. */}
                      {canSellByHand(row) &&
                        FATE_OPTIONS.map((fate) => (
                          <MenuItem
                            key={fate.key}
                            icon={<Icon.Alert size={13} {...ICON} />}
                            title={fate.blurb}
                            onClick={() => {
                              close();
                              bulk.mutate({ action: fate.key, phones: [row.phone] });
                            }}
                          >
                            {fate.label}
                          </MenuItem>
                        ))}

                      {/* The one item here that destroys something, so it is last, on its own,
                          and only on a row that needs it.

                          A sale whose credential is still signed in is unfinished business:
                          TG GET will not credit while our own session is live, which is what
                          the Sold tab has been calling *blocked* with nothing on the row to
                          act on. This is not a new door — it re-runs the settlement that did
                          not complete, through the same confirm token, the same archive and
                          the same safety window. There is no way here to sign out an account
                          that was never sold, and there should not be. */}
                      {/* *Sign out*, on a row that has not sold yet.
                          The other console signs out and files the pair under `sold` with no
                          price and no buyer. Here the sign-out **is** the sale's last step and
                          runs through settlement — sale row first, archive hash-verified, then
                          the one `log_out` call site, only for the account a confirm token names
                          (**B7**, **I3**). So the item is honest about where it goes: it opens
                          the hand-sale, which is that sequence with a price on it. */}
                      {canSellByHand(row) && (
                        <>
                          <MenuDivider />
                          <MenuLabel>Finish the sale</MenuLabel>
                          <MenuItem
                            icon={<Icon.Lock size={13} {...ICON} />}
                            title="A sign-out here is the sale: record what the buyer paid, and settlement archives and revokes the session."
                            onClick={() => {
                              close();
                              setSelling(row);
                            }}
                          >
                            Sign out (record the sale)
                          </MenuItem>
                        </>
                      )}

                      {row.sold_offer_id !== null && !row.sold_signed_out && (
                        <>
                          <MenuDivider />
                          <MenuLabel>Finish the sale</MenuLabel>
                          <MenuItem
                            icon={<Icon.Lock size={13} {...ICON} />}
                            tone="danger"
                            title="Sign the account out and delete the credential — the step this sale never completed. It cannot be undone."
                            onClick={() => {
                              close();
                              setSigningOut(row);
                            }}
                          >
                            Sign out
                          </MenuItem>
                        </>
                      )}
                    </div>
                  )}
                </Dropdown>
              </>
            )}
            actionsWidth="118px"
            filterPanel={true}
            loading={accounts.isLoading && !accounts.data}
            error={accounts.error && !accounts.data ? accounts.error : undefined}
            onRetry={refreshSnapshot}
            onRowClick={(row) => setOpenPhone(row.phone)}
            activeKey={openPhone}
            rowTone={(row) =>
              row.twofa_present && !row.twofa_password_stored && row.availability === "sellable" ? "warn" : undefined
            }
            /* Always selectable, so the checkbox column is there from the first skeleton row
               and never comes and goes. Taking it away whenever the snapshot was not
               actionable shifted every column sideways on every poll; what must wait for a
               good snapshot is acting on the ticks, and each action below asks for one. */
            selected={selected}
            onSelectedChange={setSelected}
            replacing={accounts.isPlaceholderData}
            sort={sort}
            onSortChange={onSortChange}
            filters={columnFilters}
            onFiltersChange={onColumnFilters}
            empty={
              <EmptyState
                title={hasFilters ? "No accounts match these filters" : "No accounts yet"}
                hint={
                  hasFilters
                    ? "Try clearing a filter."
                    : "Import a folder of .session and .json pairs from the Imports screen."
                }
                icon={<Icon.Inventory size={16} {...ICON} />}
                action={
                  hasFilters ? (
                    <Button size="sm" onClick={() => setParams(new URLSearchParams(), { replace: true })}>
                      Clear filters
                    </Button>
                  ) : undefined
                }
              />
            }
            /* Beside **View**, where an operator working down a list reaches for it and
               where it stays put as the table scrolls. `always`, so it does not come and go
               between the tabs of one table: it was on Sold and absent on Active Stock, which
               read as the control being missing rather than as there being nowhere to go. */
            toolbar={
              <PageStepper
                always
                page={page}
                pages={accounts.isPlaceholderData ? undefined : pages ?? undefined}
                onPage={(next) => patch("page", String(next))}
              />
            }
            /* The money, and only the money (§218).
               What was here — `1–50 of 61 accounts` and a *Rows* select — came off on the
               operator's instruction: the count is already on the tab they clicked to get
               here, and the page size moved into **View**. What is here instead is the sum
               that used to be the Σ row, which sat wherever the last row happened to end. A
               footer is the one strip on a table that is always in the same place, so it is
               where a total belongs. */
            /* Drawn while the rows load too — its strip is part of the layout — with a dash
               where the sum will be: no rows yet is not a total of $0.00, and the last view's
               rows are not this one's. */
            footer={({ visible, selected: ticked }) => {
              const selectedRows = rows.filter((row) => ticked.has(row.phone));
              const hasSelection = selectedRows.length > 0;
              const targetRows = hasSelection ? selectedRows : visible;
              const isReady = !!accounts.data && !accounts.isPlaceholderData;

              if (viewingSold) {
                const quoted = targetRows.reduce((sum, row) => sum + (row.sold_quoted_cents ?? 0), 0);
                const paid = targetRows.reduce(
                  (sum, row) => sum + (row.sold_unpriced ? 0 : (row.sold_price_cents ?? 0)),
                  0,
                );
                return (
                  <div className="flex flex-wrap items-center justify-end gap-x-4 gap-y-1 font-mono tabular-nums">
                    <span className="flex items-baseline gap-1.5">
                      <span className="font-sans text-faint">
                        {hasSelection ? `Quoted (${targetRows.length} selected)` : "Quoted"}
                      </span>
                      <span className="text-base font-semibold text-ink">
                        {isReady ? money(quoted) : "—"}
                      </span>
                    </span>
                    <span className="flex items-baseline gap-1.5">
                      <span className="font-sans text-faint">
                        {hasSelection ? `Paid (${targetRows.length} selected)` : "Paid"}
                      </span>
                      <span className="text-base font-semibold text-ink">
                        {isReady ? money(paid) : "—"}
                      </span>
                    </span>
                  </div>
                );
              }

              const worth = targetRows.reduce(
                (sum, row) => sum + (row.country_iso ? (best.get(row.country_iso)?.cents ?? 0) : 0),
                0,
              );

              return (
                <div className="flex flex-wrap items-center justify-end gap-x-4 gap-y-1 font-mono tabular-nums">
                  <span className="flex items-baseline gap-1.5">
                    <span className="font-sans text-faint">
                      {hasSelection
                        ? `Worth (${targetRows.length} selected)`
                        : visible.length !== rows.length
                          ? `Worth (${visible.length} filtered)`
                          : "Worth"}
                    </span>
                    <span className="text-base font-semibold text-ink">
                      {isReady ? money(worth) : "—"}
                    </span>
                  </span>
                </div>
              );
            }}
          />
        </Panel>
      </PageFill>

      {openPhone && (
        <AccountDrawer
          phone={openPhone}
          onClose={() => setOpenPhone(null)}
          onSell={(row) => {
            setOpenPhone(null);
            setSelling(row);
          }}
        />
      )}
      {/* The two dialogs the row menu and the selection bar both open. The same components
          the drawer's Actions tab uses, so *Change proxy* and *Clear all data* ask the same
          question in the same words wherever the operator reaches them — one number or twelve.
          Each open drawer behind them is refreshed by number, so a dialog that acted on the
          selection does not leave a stale panel describing what it changed. */}
      {changingExit && changingExit.length > 0 && (
        <ChangeExitDialog
          phones={changingExit}
          canSubmit={inventorySnapshot.canBulkAct}
          onClose={() => setChangingExit(null)}
          onSaved={() => {
            setSelected(new Set());
            queryClient.invalidateQueries({ queryKey: ["accounts"] });
            changingExit.forEach((phone) =>
              queryClient.invalidateQueries({ queryKey: ["account", phone] }),
            );
          }}
        />
      )}
      {clearingAll && clearingAll.length > 0 && (
        <ClearAllDialog
          phones={clearingAll}
          canSubmit={inventorySnapshot.canBulkAct}
          onClose={() => setClearingAll(null)}
          onDone={() => {
            setSelected(new Set());
            queryClient.invalidateQueries({ queryKey: ["accounts"] });
            clearingAll.forEach((phone) =>
              queryClient.invalidateQueries({ queryKey: ["account", phone] }),
            );
          }}
        />
      )}

      {selling && (
        <ManualSellDrawer
          account={selling}
          defaultBuyer={selling.country_iso ? best.get(selling.country_iso)?.buyer : undefined}
          onClose={() => setSelling(null)}
        />
      )}

      {sellingBatch && sellingBatch.length > 0 && (
        <SellSelectionModal
          phones={sellingBatch}
          canSubmit={inventorySnapshot.canBulkAct}
          /* The buyer this page already names as best for the ticked rows.
             Computed from the same `best` map the Worth column renders, so the modal cannot
             open on a different buyer than the one every row just recommended — which is
             what happened when both pay the same and each screen broke the tie its own way. */
          preferBuyer={
            (() => {
              const totals = new Map<string, number>();
              for (const row of rows) {
                if (!sellingBatch.includes(row.phone) || !row.country_iso) continue;
                const top = best.get(row.country_iso);
                if (top) totals.set(top.buyer, (totals.get(top.buyer) ?? 0) + top.cents);
              }
              return [...totals.entries()].sort((a, b) => b[1] - a[1])[0]?.[0];
            })()
          }
          onClose={() => setSellingBatch(null)}
          onStarted={() => {
            setSelected(new Set());
            setSellingBatch(null);
            // Watch it. The run id is not known here — the worker creates the run when it
            // picks the task up — so the console is opened on the newest run that started
            // after this click.
            setWatchSince(Date.now());
          }}
        />
      )}

      {consoleRunId !== null && !Number.isNaN(consoleRunId) && (
        <RunConsole
          runId={consoleRunId}
          onClose={() => {
            setMinimized((ids) => ids.filter((id) => id !== consoleRunId));
            openConsole(null);
          }}
          /* Put away, not ended. The run was never held up by this dialog — closing it was
             always safe — but nothing said so, so an operator watching one could not use the
             table underneath without feeling they had abandoned it. */
          onMinimize={() => {
            setMinimized((ids) => (ids.includes(consoleRunId) ? ids : [...ids, consoleRunId]));
            openConsole(null);
          }}
          /* Start a second workflow without leaving this one. It minimises rather than
             closes — the first run is still going and is still worth a glance — and clears
             the ticks, because the accounts that started *this* run are exactly the ones the
             next one must not take. */
          onStartAnother={() => {
            setMinimized((ids) => (ids.includes(consoleRunId) ? ids : [...ids, consoleRunId]));
            openConsole(null);
            setSelected(new Set());
            toast.success(
              "Pick the next set",
              "Tick the accounts for the second run and press Sell. It goes through a different connected account — the first run keeps its own.",
            );
          }}
        />
      )}

      {/* ---- what is put away ------------------------------------------------
          Bottom right, clear of the selection bar (bottom centre) and the status strip. One
          pill per minimised run: the buyer, how far through, and a click back in. Without it
          "minimise" is just a second word for close. */}
      {minimized.filter((id) => id !== consoleRunId).length > 0 && (
        <div className="fixed bottom-9 right-4 z-40 flex flex-col items-end gap-1.5">
          {minimized
            .filter((id) => id !== consoleRunId)
            .map((id) => (
              <MinimizedRun
                key={id}
                runId={id}
                onOpen={() => openConsole(id)}
                onDismiss={() => setMinimized((ids) => ids.filter((entry) => entry !== id))}
              />
            ))}
        </div>
      )}

      {signingOut && signingOut.sold_offer_id !== null && (
        <ConfirmDialog
          title="Sign this account out?"
          icon={<Icon.Lock size={16} {...ICON} />}
          tone="danger"
          body={
            <>
              <span className="font-mono">+{signingOut.phone}</span> is signed out of Telegram and
              its credential deleted. <strong>This cannot be undone.</strong>
              <span className="mt-2 block text-muted">
                It is the step this sale never completed — {buyerName(signingOut.sold_to ?? "")}{" "}
                will not confirm the money while our own session is live. A hash-verified copy is
                archived first and shredded after the retention window.
              </span>
            </>
          }
          confirmLabel="Sign it out"
          cancelLabel="Leave it signed in"
          loading={signOut.isPending}
          onConfirm={() => signOut.mutate(signingOut.sold_offer_id!)}
          onCancel={() => setSigningOut(null)}
        />
      )}

      {/* The same question over a ticked set, with the gate one account does not need.
          A single row's dialog names the number and shows the buyer, and a plain yes/no in
          front of that is a decision the operator can see all of. A list cannot be read the
          same way, and the mistake it invites is the reflex click — so this asks for the
          words typed out, the same gate a live run's buyer name is (**D48**, UI-UX §9). */}
      {signingOutMany && signingOutMany.length > 0 && (
        <ConfirmDialog
          title={`Sign ${plural(signingOutMany.length, "account")} out?`}
          icon={<Icon.Lock size={16} {...ICON} />}
          tone="danger"
          phrase="SIGN OUT"
          body={
            <div className="space-y-2">
              <p>
                <strong>{signingOutMany.length}</strong> sold account
                {signingOutMany.length === 1 ? " is" : "s are"} signed out of Telegram and their
                credentials deleted. <strong>This cannot be undone.</strong>
              </p>
              <p className="text-muted">
                It is the step each of these sales never completed — a buyer will not confirm
                the money while our own session is live on the number. Every credential is
                archived and hash-verified first, and shredded after the retention window.
              </p>
              <ul className="ml-4 max-h-32 list-disc space-y-0.5 overflow-y-auto font-mono text-sm text-muted">
                {signingOutMany.map((row) => (
                  <li key={row.phone}>+{row.phone}</li>
                ))}
              </ul>
            </div>
          }
          confirmLabel="Sign them out"
          cancelLabel="Leave them signed in"
          loading={signOutMany.isPending}
          disabled={!inventorySnapshot.canBulkAct}
          onConfirm={() =>
            inventorySnapshot.canBulkAct &&
            signOutMany.mutate(signingOutMany.map((row) => row.sold_offer_id!))
          }
          onCancel={() => setSigningOutMany(null)}
        />
      )}
    </Page>
  );
}

/** A run the operator put away: what it is, how far through, and the way back.
 *
 *  It polls the same board endpoint every card on `/runs` reads, so the figures here and
 *  there cannot disagree — and it keeps polling only while the run is live, then goes quiet.
 *  A finished run stays on screen until dismissed rather than vanishing: a pill that removes
 *  itself the moment the thing it describes ends is a pill you never see the result of. */
function MinimizedRun({
  runId,
  onOpen,
  onDismiss,
}: {
  runId: number;
  onOpen: () => void;
  onDismiss: () => void;
}) {
  const run = useQuery({
    queryKey: ["runs", "board"],
    queryFn: () => api.runsBoard(24),
    refetchInterval: (query) =>
      (query.state.data ?? []).some((entry) => LIVE_RUN_STATES.has(entry.state)) ? 3000 : 20_000,
    select: (rows) => rows.find((entry) => entry.id === runId),
  });
  const card = run.data;
  const live = card ? LIVE_RUN_STATES.has(card.state) : true;
  const total = card ? Math.max(card.candidate_count, card.offered, card.done) : 0;

  return (
    <div className="float flex items-center gap-2 rounded-full py-1 pl-2.5 pr-1.5 text-sm">
      <Tooltip tip="Open the console for this run again">
        <button
          type="button"
          onClick={onOpen}
          className="press flex items-center gap-2 text-ink"
        >
          {live ? (
            <Icon.Spinner size={11} {...ICON} className="animate-spin text-accent" />
          ) : (
            <Icon.Ok size={11} {...ICON} className="text-good" />
          )}
          <span className="max-w-[140px] truncate font-medium">
            {card?.display_name ?? card?.buyer ?? `Run #${runId}`}
          </span>
          {card && (
            <span className="tabular-nums text-faint">
              {card.done}/{total}
            </span>
          )}
          {card && card.booked_cents > 0 && (
            <span className="tabular-nums text-good">{money(card.booked_cents)}</span>
          )}
        </button>
      </Tooltip>
      <IconButton size="sm" label="Dismiss" onClick={onDismiss}>
        <Icon.X size={11} {...ICON} />
      </IconButton>
    </div>
  );
}

/** One dated event: what it was, when, and how long ago.
 *
 *  The relative time was on its own here until 2026-09-05, and it is the wrong half to keep
 *  alone. *2h ago* cannot be matched against a delivery folder, a line in a buyer's chat or
 *  another screen; it is only ever a feel for freshness. The stamp is the one you compare, so
 *  it leads, and the clock follows it in the faint type the eye skips unless it wants it. */
function StampLine({
  what,
  at,
  batch,
}: {
  /** Which date this is. For the hover only — the column heading says it on screen. */
  what: string;
  at: string | null;
  /** The import this account arrived in, so a whole batch can be traced back to its folder. */
  batch?: number | null;
}) {
  if (!at) return <span className="text-xs text-faint">—</span>;
  /* One line per stamp, not two.
     It was the date over the clock-and-age — so two stamps became four lines, and four lines
     set the height of every row in the table. The date and the age are the two the operator
     reads: one matches a delivery folder or a buyer's chat, the other answers "is this
     fresh". The clock to the minute is the one nobody scans a list for, so it moved to the
     hover, where the exact moment is the only thing being asked. */
  return (
    <Tooltip tip={`${what} ${stampDate(at)} at ${stampTime(at)}${batch ? ` · import #${batch}` : ""}`}>
      <span
        /* No `reg`/`imp` prefix any more (§213). It existed to tell two stamps apart inside one
           cell; with a heading over each column it was the same word printed twice on every
           row, for twenty-four pixels a table this wide does not have. No `#N` either — the
           import is under the country in the **Number** cell, which is `required` and therefore
           never off screen (§185). Both are still on the hover. */
        className="flex items-baseline gap-1.5 whitespace-nowrap leading-[1.35]"
      >
        <span className="text-xs tabular-nums text-muted">{stampDate(at)}</span>
        <span className="text-xs text-faint">
          <RelativeTime value={at} />
        </span>
      </span>
    </Tooltip>
  );
}

/** What the registrator did to turn this number into an account, in their own word.
 *
 *  `reg_outcome` has been on the account drawer since P1 and on no list, which is the wrong
 *  way round: it is a fact about *stock*, and stock is chosen from a table. The operator asked
 *  for it beside the registration date (2026-09-11), which is exactly where it belongs — on
 *  this installation it is set on 225 accounts and every one of them also has a
 *  `register_time`, so the two are present and absent together.
 *
 *  Why it is worth a line: **adopted** is an account that already existed and was taken over,
 *  **registered** is a fresh signup on a fresh number. They are not the same goods. An adopted
 *  number carries its first owner's history and, often, their device still signed in — ten of
 *  the adopted accounts here last verified as shared, against two of the registered — and the
 *  books say buyers pay for the difference: 58 adopted sales averaged $0.73 against 17
 *  registered at $0.47.
 *
 *  Drawn only when the delivery said so. Most of this inventory arrived with no registration
 *  date and no outcome, and a row printing *unknown* for a claim nobody ever made is noise on
 *  two thousand rows. */
const OUTCOME_SENTENCE: Record<string, string> = {
  adopted:
    "Adopted — this number already had a Telegram account and the registrator took it over. It carries its own history, and often the first owner's device is still signed in.",
  registered: "Registered — signed up fresh for us on this number.",
  "2fa": "Delivered with a cloud password already set.",
  "2fa_workable":
    "Delivered with a cloud password already set, which the registrator says is usable.",
};

const OUTCOME_TONE: Record<string, Tone> = {
  adopted: "info",
  registered: "neutral",
  "2fa": "warn",
  "2fa_workable": "warn",
};

function OutcomeMark({ value }: { value: string | null }) {
  if (!value) return null;
  return (
    <Pill
      value={value}
      kind="plain"
      size="sm"
      tone={OUTCOME_TONE[value] ?? "neutral"}
      title={OUTCOME_SENTENCE[value] ?? `The registrator recorded this number as ${value}.`}
    />
  );
}

/** `05 Sep 2026` — the browser's own locale for the month, two-digit day so a column of these
 *  lines up. Deliberately not `toLocaleDateString()` alone: `05/09/2026` is a day/month order
 *  that is ambiguous to half the world in a cell meant to be scanned rather than parsed. */
function stampDate(value: string): string {
  const when = new Date(value);
  if (Number.isNaN(when.getTime())) return "—";
  return when.toLocaleDateString(undefined, {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
}

/** `12:30`. Twenty-four hour, and no seconds — four characters nobody reads in a table. */
function stampTime(value: string): string {
  const when = new Date(value);
  if (Number.isNaN(when.getTime())) return "";
  return when.toLocaleTimeString(undefined, {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

/** Liveness, the last proof, and the exit — one glance says whether this can be sold. */
function HealthCell({ row }: { row: AccountSummary }) {
  const proxy = row.proxy_health;
  const proxyTone = proxy === "ok" ? "bg-good" : proxy === "dead" ? "bg-bad" : proxy === "degraded" ? "bg-warn" : "bg-line-strong";
  const provider =
    row.proxy_provider ||
    (row.proxy_host?.includes("nodemaven")
      ? "nodemaven"
      : row.proxy_host?.includes("kookeey")
        ? "kookeey"
        : row.proxy_host?.includes("oxylabs")
          ? "oxylabs"
          : undefined);
  const tip = [
    proxy ? `Exit: ${proxy}` : "No exit attached",
    row.proxy_host ? `Host: ${row.proxy_host}` : undefined,
    provider && provider !== "none" ? `Provider: ${provider}` : undefined,
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <span className="inline-flex items-center gap-1.5">
      <Pill value={row.liveness} kind="liveness" size="sm" />
      <Tooltip tip={tip}>
        <span className="inline-flex items-center gap-1">
          <span
            className={cx("h-[6px] w-[6px] shrink-0 rounded-full", proxyTone)}
          />
          {provider && provider !== "none" && (
            <span
              className={cx(
                "rounded px-1 text-[9px] font-semibold uppercase tracking-wider",
                provider === "nodemaven"
                  ? "bg-purple-500/10 text-purple-600 dark:text-purple-400 border border-purple-500/20"
                  : provider === "kookeey"
                    ? "bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20"
                    : "bg-sunken text-muted border border-line",
              )}
            >
              {provider}
            </span>
          )}
        </span>
      </Tooltip>
      <span className="truncate text-sm text-muted">
        {row.verify_result === "unreachable" ? (
          <span className="text-warn">unreachable</span>
        ) : row.last_verified_at ? (
          <>
            proved <RelativeTime value={row.last_verified_at} />
            {row.is_stale && (
              <span className="ml-1.5 rounded bg-warn-soft px-1 py-px text-2xs font-semibold text-warn">stale</span>
            )}
          </>
        ) : (
          "never proved"
        )}
      </span>
    </span>
  );
}

/**
 * One account's note, edited where it is read — and *not* edited where it cannot be.
 *
 * Saved on blur and on Enter, put back on Escape, and only sent when the text actually
 * changed — a table where every click through a cell writes to the server is a table that
 * fights its own refetch. The row is patched in place on success rather than refetching the
 * page, so a note typed on row forty does not scroll row forty away.
 *
 * **It shows the whole note, and every line of it.** It used to show the *newest* line with a
 * `+5` beside it, truncated to a 150px column — which the operator could not read and said so.
 * That was a workaround for a real data-loss bug rather than a choice: the cell was an
 * `<input>`, an `<input>` has no newlines, the browser strips them out of `value`, and `commit`
 * fires on blur whenever the draft differs — so clicking through a two-line note and clicking
 * away saved the flattened version over the real one. The answer was to make multi-line notes
 * read-only.
 *
 * A `<textarea>` **preserves** newlines, so it removes the cause rather than the symptom: the
 * flattening cannot happen, and every note becomes editable again, multi-line ones included.
 * Nothing wrote multi-line notes often enough for that to bite until a run began filing what
 * the buyer said about each number (**D73**) and the cloud-password path began filing its own
 * two lines; now most of them have several, which is exactly why the column had to stop hiding
 * them.
 *
 * Read as wrapped text, edited on click. **Enter saves and Shift+Enter starts a line**, which
 * is the pairing every chat box in the world has taught: the common act is the bare key, and
 * the rarer one takes the modifier. Escape puts it back.
 *
 * **Read short** (§267, at the operator's request: *"the note text are too much long, too much
 * big text like paragraph … make all note shortly with meaningful"*). Each line the app wrote is
 * drawn as a tag — a dot in its tone, a few words, the day — *Dead · not signed in*, *2FA reset →
 * 17 Sep*, *Cleared · 4 chats*, *TG-LioN: duplicate · 2 left* — read by `components/notes.ts`,
 * and a line the operator typed is shown as typed. Two lines at most, the count of the rest, and
 * the whole note on the hover. **The note itself is untouched:** clicking still opens every word
 * of it for editing, and the drawer still shows it whole.
 */
function NoteCell({ phone, note }: { phone: string; note: string | null }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [draft, setDraft] = useState(note ?? "");
  const [editing, setEditing] = useState(false);
  const read = useMemo(() => readNote(note), [note]);

  // A note changed elsewhere — the drawer, another tab — wins while this cell is idle.
  useEffect(() => {
    if (!editing) setDraft(note ?? "");
  }, [note, editing]);

  const save = useMutation({
    mutationFn: (text: string) => api.patchAccount(phone, { notes: text || null }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      queryClient.invalidateQueries({ queryKey: ["account", phone] });
    },
    onError: (error) => {
      setDraft(note ?? "");
      toast.error("Couldn't save note", problemOf(error)?.detail);
    },
  });

  const commit = () => {
    setEditing(false);
    if ((draft.trim() || "") === (note ?? "")) return;
    save.mutate(draft.trim());
  };

  if (!editing) {
    const shown = read.slice(0, 2);
    const rest = read.length - shown.length;
    const cell = (
      <span
        role="button"
        tabIndex={0}
        aria-label={`Note for ${phone}`}
        onClick={(event) => {
          event.stopPropagation();
          setEditing(true);
        }}
        onFocus={() => setEditing(true)}
        style={{ maxWidth: NOTE_WIDTH }}
        className={cx(
          "flex flex-col gap-[3px] rounded border border-transparent px-1 py-0.5",
          "text-sm leading-[1.3] hover:border-line focus:outline-none",
          note ? "text-muted" : "text-faint",
          save.isPending && "opacity-60",
        )}
      >
        {read.length === 0
          ? "—"
          : shown.map((line, index) =>
              line.typed ? (
                <span key={index} className="line-clamp-2 break-words text-ink">
                  {line.short}
                </span>
              ) : (
                <NoteTag key={index} line={line} />
              ),
            )}
        {rest > 0 && <span className="text-2xs text-faint">+{rest} more</span>}
      </span>
    );
    // The whole note on the hover, every line as written — the tags are the note read short,
    // and the words they were read from are one pointer-rest away.
    return note ? (
      <Tooltip tip={<span className="block whitespace-pre-wrap">{note.trim()}</span>}>{cell}</Tooltip>
    ) : (
      cell
    );
  }

  return (
    <textarea
      autoFocus
      value={draft}
      placeholder="—"
      aria-label={`Note for ${phone}`}
      /* Grows with what is in it, to a point. Past eight lines the row would push the rest of
         the table off the screen, and the drawer is the place for a note that long. */
      rows={Math.min(8, Math.max(2, draft.split("\n").length))}
      style={{ maxWidth: NOTE_WIDTH }}
      onClick={(event) => event.stopPropagation()}
      onChange={(event) => setDraft(event.target.value)}
      onBlur={commit}
      onKeyDown={(event) => {
        // Enter saves; Shift+Enter is how you get the second line.
        if (event.key === "Enter" && !event.shiftKey) {
          event.preventDefault();
          event.currentTarget.blur();
        }
        if (event.key === "Escape") {
          setDraft(note ?? "");
          setEditing(false);
          event.currentTarget.blur();
        }
      }}
      className={cx(
        "w-full resize-none rounded border border-transparent bg-transparent px-1 py-0.5",
        "text-sm leading-[1.35] text-ink",
        "placeholder:text-faint hover:border-line focus:border-accent-line focus:bg-surface focus:outline-none",
        save.isPending && "opacity-60",
      )}
    />
  );
}

/** The dot in a note tag: the tone of what happened. The words stay in the cell's own ink, so a
 *  Dead tab of two thousand rows reads calm — the red is a dot, not a paragraph. */
const NOTE_DOT: Record<NoteTone, string> = {
  good: "bg-good",
  warn: "bg-warn",
  bad: "bg-bad",
  // The theme's info ink, as on the Sold stamp two columns along — it was the accent blue (§271).
  info: "bg-info",
  neutral: "bg-line-strong",
};

/** One line of a note, read short: a dot, a few words, the day it happened. */
function NoteTag({ line }: { line: NoteLine }) {
  return (
    <span className="flex min-w-0 items-center gap-1.5">
      <span aria-hidden className={cx("h-[6px] w-[6px] shrink-0 rounded-full", NOTE_DOT[line.tone])} />
      <span className="min-w-0 truncate">{line.short}</span>
      {line.day && (
        <span className="shrink-0 font-mono text-2xs tabular-nums text-faint">{line.day}</span>
      )}
    </span>
  );
}
