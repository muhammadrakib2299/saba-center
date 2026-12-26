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
import { countryName } from "../../components/countries";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { BLOCKER_LABEL, BLOCKER_SENTENCE } from "../../components/readiness";
import {
  DataTable,
  PageRange,
  PageStepper,
  RowsPerPage,
  type Column,
  type Option,
  type SortState,
} from "../../components/table";
import { StatusIndicator } from "../../components/StatusStrip";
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
  SearchInput,
  cx,
  money,
  plural,
  problemOf,
  useTicker,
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
import {
  DateRangeFilter,
  InventoryViewsMenu,
  MultiStateFilter,
  toneDot,
  type MultiStateItem,
} from "./InventoryColumnTools";
import { FATE_OPTIONS, ManualSellDrawer } from "./ManualSell";
import { LIVE_RUN_STATES } from "./RunConsole";

import { QueuedRunStrip, SellSelectionModal } from "./SellSelection";
import { followTask } from "./sellQueue";
import { UnreachableReview } from "./UnreachableReview";
import { WithABuyerReview } from "./WithABuyerReview";
import { Tooltip } from "../../components/tooltip";
import { type PaidFigure, paidTotal, REFUSED_FIGURE_TIP } from "../sales/saleMoney";
import {
  inventoryAccountsQueryKey,
  inventorySnapshotState,
  runIfInventoryActionable,
} from "./inventorySnapshot.js";
import {
  TAB_FROZEN_BANNED,
  TAB_TWOFA_WAITING,
  applyTab,
  opensOnActiveStock,
  tabCountFor,
  tabFromParams,
} from "./inventoryTabs";
import {
  CLIENT_FILTER_PREFIX,
  CLIENT_SORT_KEY,
  NOT_A_FILTER,
  activeFilterCount,
  applyMultiStates,
  applySort,
  buildAccountQuery,
  buildServerFilterChips,
  clearFilters,
  daysAgo,
  readFilterState,
  resolveSort,
} from "./inventoryFilters";
import { ProviderBadge } from "../../components/provider";
import { FROZEN_BANNER } from "./frozenCopy";
import {
  askedBeforeRelease,
  bulkHint,
  pruneSelection,
  releaseQuestion,
  type BackOnSale,
  type BulkSkip,
} from "./bulkAnswer";
import { worthByCountry, type Offer } from "./worth";
import { owedSignOut } from "./owedSignOut";
import { pillMark, runsPollMs } from "./runLife";
import {
  SIGN_OUT_ENDS,
  SIGN_OUT_KEEPS,
  SIGN_OUT_MANY_TIP,
  SIGN_OUT_QUEUED,
  SIGN_OUT_TIP,
  fateTip,
  waitingPill,
} from "./accountWords";
import { stuckWords } from "./stuckWords";
import { useOnAServer } from "../account/session";
import { offeredHere } from "../account/onAServer";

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

/** A sold row as a *Paid* total reads it: an unstated figure is nothing to add, and a refused
 *  sale is nothing either (`paidCents`). */
function soldPaid(row: AccountSummary): PaidFigure {
  return {
    cents: row.sold_unpriced ? 0 : (row.sold_price_cents ?? 0),
    rejected_at: row.sold_rejected_at,
  };
}

/** On the Sold view the number's mark answers the Sales page's question — is the money
 *  confirmed — rather than repeating the tab the row was found under. */
function soldTone(row: AccountSummary): "good" | "bad" | "warn" | "info" {
  if (!row.sold_at) return "info";
  return row.sold_verified_at ? "good" : row.sold_rejected_at ? "bad" : "warn";
}
/** The fates with a tab of their own. Frozen and banned share one (*Frozen & banned*), and
 *  `waiting` rides in *2FA Waiting* beside the `locked_2fa` accounts it is the way out of. */
const FATE_TABS = ["dead", "deleted", "duplicate"] as const;
/** What a tab's count is drawn in (§269): the colour of the Status stamp on the rows it counts,
 *  from the one map the stamps are drawn from. The counts had a map of their own, and on five
 *  tabs a count and its stamps disagreed — *Deleted* red over grey stamps, *Set aside* grey
 *  over red, *Held* and *Offered* violet over amber and blue, *2FA Waiting* amber over grey (§271). */
const stampTone = (state: string): SegmentTone => AVAILABILITY_TONE[state] ?? "neutral";
/** The one tab that is neither an availability nor a disposition but an `or` over both. */
const TWOFA_WAITING = TAB_TWOFA_WAITING;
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
  recover_frozen: "queued a frozen-session recheck",
};

/** The line under it, for the actions that only *start* something. Nothing where the verb
 *  already says the whole of it — a hint that repeats the headline is noise. */
const HINT: Record<string, string> = {
  refresh_exit:
    "Each gets a new exit IP in its own country, then is re-verified — a working one becomes sellable on its own.",
  end_sessions:
    "Ours keeps working; each list is re-read afterwards",
  reset_2fa:
    "Telegram waits seven days, then the sweep finishes the reset",
  recover_frozen:
    "A recheck does not clear frozen: release it once Telegram lifts it",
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


const DEFAULT_PAGE_SIZE = 50;

/** How wide the *Note* column is, in one place: the column sets it, and the cell caps itself
 *  at it so a single long note cannot widen the column for every row beside it. */
const NOTE_WIDTH = 220;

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
  /** Numbers a release, or *Waiting*, left for a person to answer: a buyer may be signed in to
   *  them (F2). The answer is sent back with the move that was clicked. */
  const [releaseAsk, setReleaseAsk] = useState<{ move: BackOnSale; skips: BulkSkip[] } | null>(null);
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
  /** A run the Sell dialog queued and was put away before it started: its task, and when it was
   *  queued (this browser's clock, for the words only). `POST /sell/runs` answers with the task;
   *  the worker makes the run row when it claims it, and the run names itself on that task the
   *  moment it exists — so the strip below follows the task and never a clock. It was keyed on
   *  a time (`watchSince`) that nothing had set since the dialog and the console were merged,
   *  so it never showed (the audit's F6 and F7, 2026-11-18). */
  const [queuedRun, setQueuedRun] = useState<{ taskId: number; since: number } | null>(null);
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
  // The exe keeps its page controls at the top right of the table, where an operator working
  // down a list reaches for them (the owner, 2026-12-09); center's read-only page has them in
  // the footer.
  const onAServer = useOnAServer();
  // Selling is the exe's (2026-12-09): on center this page reads the stock and sells nothing.
  const sellsHere = offeredHere("selling", onAServer);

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
  const defaultSort = viewingSold ? "-sold_at" : "-imported_at";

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
    () => buildAccountQuery(params, { page, pageSize, defaultSort }),
    [params, page, pageSize, defaultSort],
  );
  const facetQuery = useMemo(() => {
    const { page: _page, page_size: _pageSize, sort: _sort, ...rest } = query;
    return rest;
  }, [query]);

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
  const facets = useQuery({
    queryKey: ["account-facets", facetQuery],
    queryFn: () => api.accountFacets(facetQuery),
    placeholderData: (previous) => previous,
    refetchInterval: beat,
  });
  const stats = useQuery({ queryKey: ["account-stats"], queryFn: api.accountStats, refetchInterval: beat });
  /* A tick goes with its row (F8). The selection is per view, and a poll can take a row off the
     view — a run took it, a verification set it aside — while its tick stayed, and the bar's next
     click acted on a number nobody could see any more. Only a fresh answer prunes: the rows
     `placeholderData` keeps on screen while the next view loads are the last view's. */
  useEffect(() => {
    if (!accounts.data || accounts.isPlaceholderData) return;
    const shown = accounts.data.items;
    setSelected((ticked) => pruneSelection(ticked, shown));
  }, [accounts.data, accounts.isPlaceholderData]);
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
    void Promise.all([accounts.refetch(), stats.refetch(), facets.refetch()]);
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
          message: "Loading rows and counts; bulk actions wait",
        }
      : inventorySnapshot.state === "refreshing"
        ? {
            tone: "info" as const,
            quiet: true,
            message: "Loading this view; the rows shown are the last one's, and bulk actions wait",
          }
        : inventorySnapshot.state === "error"
          ? {
              tone: "bad" as const,
              quiet: false,
              message: "Inventory could not be loaded, which is not the same as empty; retry before acting",
            }
          : inventorySnapshot.state === "stale"
            ? {
                tone: "bad" as const,
                quiet: false,
                message: "A refresh failed; showing the last good data, bulk actions paused",
              }
            : inventorySnapshot.state === "reconciling"
              ? {
                  tone: "warn" as const,
                  quiet: false,
                  message: "Totals do not reconcile; bulk actions paused until both refresh",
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

  /* Follow a queued run's task to its console (`sellQueue.followTask`). */
  const queuedTask = useQuery({
    queryKey: ["task", queuedRun?.taskId],
    queryFn: () => api.task(queuedRun!.taskId),
    enabled: queuedRun !== null,
    refetchInterval: 1500,
  });
  const cancelQueued = useMutation({
    mutationFn: (taskId: number) => api.cancelTask(taskId),
    onSuccess: () => {
      setQueuedRun(null);
      toast.success("Run cancelled", "It had not started: nothing was sent.");
    },
    // Refused once the worker has taken it: it is starting, and its console opens by itself.
    onError: (error) => toast.info("It has started", problemOf(error)?.detail),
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
    if (queuedRun === null || !queuedTask.data) return;
    const next = followTask(queuedTask.data);
    if (next.kind === "wait") return;
    setQueuedRun(null);
    if (next.kind === "failed") toast.error("The run did not start", next.reason);
    else openConsole(next.runId);
    // `openConsole` closes over the current params; the effect keys on the task.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [queuedTask.data, queuedRun]);

  /* There is no run list on this page any more, and so no poll for one. The console still
     opens by itself when a queued run starts (`queuedTask` above), and the Dashboard carries
     the last run. What went with the menu is the way back into a console that was *closed*. */

  // Arriving here asks "what can I sell?", so the page prefers to open on Sellable. But a
  // fresh import has nothing sellable yet, and a blank "no accounts match" would hide the
  // stock just brought in — so decide once the counts are in: default to Sellable only when
  // there is some, and otherwise leave it on All. Applied once per mount; an explicit filter
  // (e.g. a deep link) is left untouched, and clicking a filter afterwards sticks.
  const defaulted = useRef(false);
  useEffect(() => {
    if (defaulted.current) return;
    if (tabFromParams(params) !== "") {
      defaulted.current = true; // a link that names a tab — leave it alone
      return;
    }
    if (!stats.data) return; // wait for the counts before choosing
    defaulted.current = true;
    // Land on what can be sold; with nothing sellable, All is the first view.
    if (!opensOnActiveStock(params, stats.data.by_availability?.["sellable"] ?? 0)) return;
    const next = new URLSearchParams(params);
    next.append("availability", "sellable");
    setParams(next, { replace: true });
  }, [stats.data, params, setParams]);

  /** country → the best live price and who pays it, and the countries whose every price is
   *  older than the six hours readiness allows. Recomputed as prices move, and each minute: a
   *  price that ages past six hours while the page is open stops counting then, not at the
   *  next reload (`worth.ts`, the owner's decision F of 2026-11-18). */
  const minute = Math.floor(Date.now() / 60_000);
  const { best, stale } = useMemo(
    () => worthByCountry(prices.data ?? [], buyers.data ?? [], minute * 60_000),
    [prices.data, buyers.data, minute],
  );

  /* The table, the tab counts and the "ready to sell" header are three queries over the
     same facts. Refreshing only the first left the badges describing the inventory as it
     was up to 30s ago — and since D41 a verification can *remove* an account, so a stale
     count is not merely late, it is wrong. */
  const refreshInventory = ({ worker = false }: { worker?: boolean } = {}) => {
    ["accounts", "account-facets", "account-stats", "readiness-summary"].forEach((key) =>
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
      /* A release the server left for a person — a buyer may be signed in to the number — is a
         question, not a skip (F2): the dialog asks it by name, and only the answer releases. */
      const asked = askedBeforeRelease(result.skipped);
      if (asked.length) {
        setReleaseAsk({ move: result.action === "waiting" ? "waiting" : "release", skips: asked });
      }
      if (asked.length && result.changed === 0 && asked.length === result.skipped.length) return;
      // A skip is the one thing the operator cannot see for themselves, so it is said first.
      const hint = bulkHint(result.skipped, HINT[result.action] ?? null) ?? undefined;
      toast.success(`${result.changed} account${result.changed === 1 ? "" : "s"} ${verb}`, hint);
    },
    onError: (error) => toast.error("That did not work", problemOf(error)?.detail),
  });


  /* The person's answer to the release question: the buyer does not have these numbers. The
     server keeps that word on the trail (`account.released_from_a_buyer`). */
  const releaseFromABuyer = useMutation({
    mutationFn: ({ move, skips }: { move: BackOnSale; skips: BulkSkip[] }) =>
      runIfInventoryActionable(inventorySnapshot, () =>
        api.releaseFromABuyer(skips.map((skip) => skip.phone), move),
      ),
    onSuccess: (result, { move }) => {
      setReleaseAsk(null);
      refreshInventory();
      const [verb, hint] =
        move === "waiting"
          ? ["moved to waiting", "Back on sale when the wait ends; the trail has your answer about the buyer"]
          : ["released", "Back on sale; the trail says you released it from the buyer"];
      toast.success(
        `${result.changed} account${result.changed === 1 ? "" : "s"} ${verb}`,
        bulkHint(result.skipped, hint) ?? undefined,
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
      toast.success("Sign-out queued", SIGN_OUT_QUEUED);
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
          : SIGN_OUT_QUEUED,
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

  const [typedQuery, setTypedQuery] = useState(params.get("q") ?? "");
  const searchTimer = useRef<number | undefined>(undefined);
  useEffect(() => {
    setTypedQuery(params.get("q") ?? "");
  }, [params]);
  useEffect(() => () => window.clearTimeout(searchTimer.current), []);
  const onTypeQuery = (next: string) => {
    setTypedQuery(next);
    window.clearTimeout(searchTimer.current);
    if (!next) {
      patch("q", null);
      return;
    }
    searchTimer.current = window.setTimeout(() => patch("q", next), 250);
  };

  const rows = accounts.data?.items ?? [];
  const total = accounts.data?.total;
  const pages = total === undefined ? null : Math.max(1, Math.ceil(total / pageSize));

  useEffect(() => {
    if (accounts.isPlaceholderData || total === undefined || total === 0 || pages === null || page <= pages) return;
    const next = new URLSearchParams(params);
    if (pages <= 1) next.delete("page");
    else next.set("page", String(pages));
    setParams(next, { replace: true });
  }, [accounts.isPlaceholderData, total, page, pages, params, setParams]);

  const activeDisposition = params.getAll("disposition");
  const twofaWaiting = params.get(TWOFA_WAITING) === "true";

  const setStateFilter = (value: string) => setParams(applyTab(params, value), { replace: true });
  const readyRows = rows.filter((row) => row.ready);
  const resettable = rows.filter(
    (row) =>
      row.availability === "locked_2fa" && row.waiting_until === null && !row.twofa_wall && row.liveness === "alive",
  );
  const frozenRows = rows.filter((row) => row.disposition === "frozen");
  const canSell = stats.data ? stats.data.sellers_ready > 0 : undefined;

  const filterState = useMemo(() => readFilterState(params), [params]);
  const hasFilters = [...params.keys()].some((key) => !NOT_A_FILTER.has(key));
  const mix = stats.data?.by_availability ?? {};
  const dispo = stats.data?.by_disposition ?? {};
  const countForTab = (tab: string) => (stats.data ? tabCountFor(tab, stats.data) ?? 0 : null);
  const setAsideGeneric = stats.data ? tabCountFor("quarantined", stats.data) ?? 0 : 0;

  /* ---- table ↔ URL ---------------------------------------------------------- */
  const columnFilters: Record<string, string> = useMemo(() => {
    const healthValues: string[] = [
      ...filterState.liveness.map((v) => `live:${v}`),
      ...filterState.twofa.map((v) => `twofa:${v}`),
      ...(filterState.stale ? [`stale:${filterState.stale}`] : []),
      ...filterState.proxyHealth.map((v) => `ph:${v}`),
      ...filterState.proxyProvider.map((v) => `pp:${v}`),
    ];
    const map: Record<string, string> = {
      country: filterState.country.join(","),
      blocker: filterState.blocker.join(","),
      health: healthValues.join(","),
      reg_outcome: filterState.regOutcome.join(","),
      import_id: filterState.importIds.join(","),
      has_notes: filterState.hasNotes,
      sold_to: filterState.soldTo.join(","),
      sold_by: filterState.soldBy.join(","),
      sale_status: filterState.saleStatus.join(","),
    };
    for (const [key, value] of params.entries()) {
      if (key.startsWith(CLIENT_FILTER_PREFIX) && key !== CLIENT_SORT_KEY && value) {
        map[key.slice(CLIENT_FILTER_PREFIX.length)] = value;
      }
    }
    return map;
  }, [filterState, params]);

  const SERVER_COLUMN_KEYS = new Set([
    "country",
    "blocker",
    "health",
    "reg_outcome",
    "import_id",
    "has_notes",
    "sold_to",
    "sold_by",
    "sale_status",
  ]);

  const onColumnFilters = (next: Record<string, string>) => {
    const search = new URLSearchParams(params);
    search.delete("page");
    const split = (key: string) => (next[key] ?? "").split(",").filter(Boolean);

    // Sync server-backed column filters cleanly without dropping any sub-axis.
    for (const key of [
      "country",
      "ambiguous",
      "blocker",
      "ready",
      "liveness",
      "twofa",
      "has_2fa",
      "twofa_wall",
      "stale",
      "proxy_health",
      "proxy_provider",
      "reg_outcome",
      "import",
      "import_id",
      "has_notes",
      "sold_to",
      "sold_by",
      "sale_status",
    ]) {
      search.delete(key);
    }
    for (const key of [...search.keys()]) {
      if (key.startsWith(CLIENT_FILTER_PREFIX) && key !== CLIENT_SORT_KEY) search.delete(key);
    }

    split("country").forEach((iso) => search.append("country", iso.toLowerCase()));
    split("blocker").forEach((b) => search.append("blocker", b));

    const stalePicked: string[] = [];
    split("health").forEach((token) => {
      if (token.startsWith("live:")) search.append("liveness", token.slice(5));
      else if (token.startsWith("twofa:")) search.append("twofa", token.slice(6));
      else if (token.startsWith("stale:")) stalePicked.push(token.slice(6));
      else if (token.startsWith("ph:")) search.append("proxy_health", token.slice(3));
      else if (token.startsWith("pp:")) search.append("proxy_provider", token.slice(3));
    });
    if (stalePicked.length === 1) {
      search.set("stale", stalePicked[0] === "stale" ? "true" : "false");
    } else if (stalePicked.length === 2) {
      const added = stalePicked.find((v) => v !== filterState.stale);
      if (added) search.set("stale", added === "stale" ? "true" : "false");
    }

    split("reg_outcome").forEach((r) => search.append("reg_outcome", r));
    split("import_id").forEach((id) => search.append("import_id", id));
    const notesPicked = split("has_notes");
    if (notesPicked.length === 1) {
      search.set("has_notes", notesPicked[0] === "yes" ? "true" : "false");
    } else if (notesPicked.length === 2) {
      const added = notesPicked.find((v) => v !== filterState.hasNotes);
      if (added) search.set("has_notes", added === "yes" ? "true" : "false");
    }
    split("sold_to").forEach((b) => search.append("sold_to", b));
    split("sold_by").forEach((s) => search.append("sold_by", s));
    split("sale_status").forEach((st) => search.append("sale_status", st));

    for (const [key, value] of Object.entries(next)) {
      if (SERVER_COLUMN_KEYS.has(key) || !value) continue;
      search.set(CLIENT_FILTER_PREFIX + key, value);
    }
    setParams(search, { replace: true });
  };

  const sort: SortState = useMemo(() => resolveSort(params, defaultSort), [params, defaultSort]);
  const onSortChange = (next: SortState) => setParams(applySort(params, next), { replace: true });

  const setDateField = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    next.delete("page");
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };

  const setQuickRange = (fromKey: string, toKey: string, days: number | null) => {
    const next = new URLSearchParams(params);
    next.delete("page");
    if (days === null) {
      next.delete(fromKey);
      next.delete(toKey);
    } else {
      next.set(fromKey, daysAgo(days));
      next.delete(toKey);
    }
    setParams(next, { replace: true });
  };

  const selectedStates = useMemo(() => {
    const out: string[] = [];
    for (const a of filterState.availability) {
      if (a === "quarantined" && filterState.undispositioned) out.push("set_aside");
      else if (a === "locked_2fa" && filterState.twofaWaiting) continue;
      else out.push(a);
    }
    if (filterState.twofaWaiting) out.push("twofa_waiting");
    for (const d of filterState.disposition) out.push(`disp_${d}`);
    return out;
  }, [
    filterState.availability,
    filterState.disposition,
    filterState.undispositioned,
    filterState.twofaWaiting,
  ]);

  const stateOptions = useMemo<MultiStateItem[]>(() => {
    const fatedSum =
      (dispo.frozen ?? 0) +
      (dispo.banned ?? 0) +
      (dispo.dead ?? 0) +
      (dispo.deleted ?? 0) +
      (dispo.waiting ?? 0) +
      (dispo.duplicate ?? 0);
    const setAsideCount = Math.max(0, (mix.quarantined ?? 0) - fatedSum);
    const twofaWaitingCount = (mix.locked_2fa ?? 0) + (dispo.waiting ?? 0);

    const items: MultiStateItem[] = [
      { value: "sellable", label: "Active Stock", group: "Pool", dot: "bg-good", count: mix.sellable ?? 0 },
      { value: "unverified", label: "Unverified", group: "Pool", dot: "bg-faint", count: mix.unverified ?? 0 },
      { value: "held", label: "Held back", group: "Pool", dot: "bg-warn", count: mix.held ?? 0 },
      { value: "offered", label: "Offered", group: "Pool", dot: "bg-info", count: mix.offered ?? 0 },
      { value: "sold", label: "Sold", group: "Pool", dot: "bg-accent", count: mix.sold ?? 0 },
      { value: "set_aside", label: "Set aside", group: "Pool", dot: "bg-bad", count: setAsideCount },
      { value: "twofa_waiting", label: "2FA Waiting", group: "Fates & Waiting", dot: "bg-warn", count: twofaWaitingCount },
      { value: "disp_frozen", label: "Frozen", group: "Fates & Waiting", dot: "bg-info", count: dispo.frozen ?? 0 },
      { value: "disp_banned", label: "Banned", group: "Fates & Waiting", dot: "bg-bad", count: dispo.banned ?? 0 },
      { value: "disp_dead", label: "Dead", group: "Fates & Waiting", dot: "bg-bad", count: dispo.dead ?? 0 },
      { value: "disp_deleted", label: "Deleted", group: "Fates & Waiting", dot: "bg-faint", count: dispo.deleted ?? 0 },
      { value: "disp_duplicate", label: "Duplicate", group: "Fates & Waiting", dot: "bg-warn", count: dispo.duplicate ?? 0 },
    ];
    const picked = new Set(selectedStates);
    return items.filter((item) => item.count > 0 || picked.has(item.value));
  }, [mix, dispo, selectedStates]);

  const extraChips = useMemo(
    () =>
      buildServerFilterChips(params, facets.data, (next) =>
        setParams(next, { replace: true }),
      ),
    [params, facets.data, setParams],
  );

  /* ---- Server-wide disjunctive facet options for column headers ------------- */
  const countryOptions = useMemo<Option[]>(() => {
    const out: Option[] = [];
    const seen = new Set<string>();
    for (const item of facets.data?.countries ?? []) {
      const code = item.value.toLowerCase();
      seen.add(code);
      if (code === "ambiguous") {
        out.push({
          value: "ambiguous",
          label: "No country / Ambiguous",
          icon: <Icon.Globe size={12} {...ICON} className="text-faint" />,
          count: item.count,
        });
      } else {
        out.push({
          value: code,
          label: `${countryName(code)} (${code.toUpperCase()})`,
          icon: <Flag iso={code} size={14} />,
          count: item.count,
        });
      }
    }
    for (const iso of filterState.country) {
      if (seen.has(iso)) continue;
      out.push(
        iso === "ambiguous"
          ? {
              value: "ambiguous",
              label: "No country / Ambiguous",
              icon: <Icon.Globe size={12} {...ICON} className="text-faint" />,
              count: 0,
            }
          : {
              value: iso,
              label: `${countryName(iso)} (${iso.toUpperCase()})`,
              icon: <Flag iso={iso} size={14} />,
              count: 0,
            },
      );
    }
    return out;
  }, [facets.data?.countries, filterState.country]);

  const statusOptions = useMemo<Option[]>(() => {
    const out: Option[] = [];
    const seen = new Set<string>();
    for (const item of facets.data?.blockers ?? []) {
      seen.add(item.value);
      out.push({
        value: item.value,
        label: item.value === "ready" ? "Ready to sell now" : BLOCKER_LABEL[item.value] ?? item.label,
        group: item.value === "ready" ? "Sellable" : "Blocked by",
        icon: toneDot(item.value === "ready" ? "bg-good" : "bg-warn"),
        count: item.count,
      });
    }
    for (const b of filterState.blocker) {
      if (seen.has(b)) continue;
      out.push({
        value: b,
        label: b === "ready" ? "Ready to sell now" : BLOCKER_LABEL[b] ?? b.replace(/_/g, " "),
        group: b === "ready" ? "Sellable" : "Blocked by",
        icon: toneDot(b === "ready" ? "bg-good" : "bg-warn"),
        count: 0,
      });
    }
    return out;
  }, [facets.data?.blockers, filterState.blocker]);

  const healthOptions = useMemo<Option[]>(() => {
    const mapOf = (list?: { value: string; count: number }[]) =>
      new Map((list ?? []).map((o) => [o.value, o.count]));
    const liveMap = mapOf(facets.data?.liveness);
    const twofaMap = mapOf(facets.data?.twofa);
    const phMap = mapOf(facets.data?.proxy_health);
    const ppMap = mapOf(facets.data?.proxy_providers);
    const out: Option[] = [];

    for (const [k, label, dot] of [
      ["alive", "Alive (working)", "bg-good"],
      ["unknown", "Unchecked", "bg-faint"],
      ["dead", "Dead (revoked)", "bg-bad"],
      ["banned", "Banned", "bg-bad"],
    ] as const) {
      const c = liveMap.get(k) ?? 0;
      if (c > 0 || filterState.liveness.includes(k)) {
        out.push({ value: `live:${k}`, label, group: "Liveness", icon: toneDot(dot), count: c });
      }
    }
    for (const [k, label, dot] of [
      ["none", "No 2FA password", "bg-good"],
      ["stored", "Password held", "bg-info"],
      ["gap", "Missing password", "bg-warn"],
      ["wall", "Never signed in (wall)", "bg-bad"],
    ] as const) {
      const c = twofaMap.get(k) ?? 0;
      if (c > 0 || filterState.twofa.includes(k)) {
        out.push({
          value: `twofa:${k}`,
          label,
          group: "Cloud password (2FA)",
          icon: toneDot(dot),
          count: c,
        });
      }
    }
    for (const [k, label, c, dot] of [
      ["fresh", "Fresh check", facets.data?.fresh_count ?? 0, "bg-good"],
      ["stale", "Stale check", facets.data?.stale_count ?? 0, "bg-warn"],
    ] as const) {
      if (c > 0 || filterState.stale === k) {
        out.push({ value: `stale:${k}`, label, group: "Check freshness", icon: toneDot(dot), count: c });
      }
    }
    for (const [k, label, dot] of [
      ["ok", "Exit up", "bg-good"],
      ["degraded", "Exit degraded", "bg-warn"],
      ["dead", "Exit down", "bg-bad"],
      ["unknown", "Exit unchecked", "bg-faint"],
      ["none", "No proxy", "bg-faint"],
    ] as const) {
      const c = phMap.get(k) ?? 0;
      if (c > 0 || filterState.proxyHealth.includes(k)) {
        out.push({ value: `ph:${k}`, label, group: "Exit health", icon: toneDot(dot), count: c });
      }
    }
    for (const [k, label] of [
      ["nodemaven", "NodeMaven"],
      ["kookeey", "Kookeey"],
      ["other", "Custom / Other"],
      ["none", "No proxy"],
    ]) {
      const c = ppMap.get(k) ?? 0;
      if (c > 0 || filterState.proxyProvider.includes(k)) {
        out.push({ value: `pp:${k}`, label, group: "Proxy provider", count: c });
      }
    }
    return out;
  }, [facets.data, filterState]);

  const worthOptions = useMemo(() => {
    const counts = new Map<string, number>();
    const inc = (key: string) => counts.set(key, (counts.get(key) ?? 0) + 1);
    for (const row of rows) {
      const entry = row.country_iso ? best.get(row.country_iso) : undefined;
      if (!entry) {
        inc(row.country_iso && stale.has(row.country_iso) ? "tier_stale" : "tier_unpriced");
        continue;
      }
      if (entry.cents >= 150) inc("tier_high");
      else if (entry.cents >= 80) inc("tier_mid");
      else inc("tier_low");
      for (const offer of entry.tied) inc(offer.name);
    }
    const meta: Record<string, { label: string; dot?: string }> = {
      tier_high: { label: "High value ($1.50+)", dot: "bg-good" },
      tier_mid: { label: "Standard ($0.80 – $1.49)", dot: "bg-accent" },
      tier_low: { label: "Budget (< $0.80)", dot: "bg-muted" },
      tier_unpriced: { label: "No live quote", dot: "bg-faint" },
      tier_stale: { label: "Stale price (> 6h)", dot: "bg-warn" },
    };
    return [...counts.entries()]
      .filter(([, count]) => count > 0)
      .map(([key, count]) => ({
        value: key,
        label: meta[key]?.label ?? key,
        group: key.startsWith("tier_") ? "Price tier" : "Best buyer",
        icon: meta[key]?.dot ? toneDot(meta[key].dot) : undefined,
        count,
      }));
  }, [rows, best, stale]);

  const registeredOptions = useMemo(() => {
    const labels: Record<string, { label: string; dot: string }> = {
      registered: { label: "Fresh signup", dot: "bg-good" },
      adopted: { label: "Adopted session", dot: "bg-info" },
      "2fa": { label: "2FA set", dot: "bg-warn" },
      "2fa_workable": { label: "2FA workable", dot: "bg-warn" },
      unknown: { label: "Unknown outcome", dot: "bg-faint" },
    };
    const seen = new Set<string>();
    const out = (facets.data?.reg_outcomes ?? []).map((item) => {
      seen.add(item.value);
      const entry = labels[item.value];
      return {
        value: item.value,
        label: entry?.label ?? item.label,
        icon: toneDot(entry?.dot ?? "bg-faint"),
        count: item.count,
      };
    });
    for (const r of filterState.regOutcome) {
      if (!seen.has(r)) {
        const entry = labels[r];
        out.push({
          value: r,
          label: entry?.label ?? r,
          icon: toneDot(entry?.dot ?? "bg-faint"),
          count: 0,
        });
      }
    }
    return out;
  }, [facets.data?.reg_outcomes, filterState.regOutcome]);

  const importedOptions = useMemo(() => {
    const seen = new Set<string>();
    const out = (facets.data?.imports ?? []).map((item) => {
      seen.add(item.value);
      return { value: item.value, label: item.label || `Batch #${item.value}`, count: item.count };
    });
    for (const id of filterState.importIds) {
      if (!seen.has(id)) out.push({ value: id, label: `Batch #${id}`, count: 0 });
    }
    return out;
  }, [facets.data?.imports, filterState.importIds]);

  const noteOptions = useMemo(
    () => [
      { value: "yes", label: "Has note", icon: toneDot("bg-accent"), count: facets.data?.with_notes_count ?? 0 },
      { value: "no", label: "No note (empty)", icon: toneDot("bg-faint"), count: facets.data?.without_notes_count ?? 0 },
    ],
    [facets.data?.with_notes_count, facets.data?.without_notes_count],
  );

  const soldByOptions = useMemo(() => {
    const seen = new Set<string>();
    const out = (facets.data?.sold_by ?? []).map((item) => {
      seen.add(item.value);
      return { value: item.value, label: item.label, count: item.count };
    });
    for (const v of filterState.soldBy) {
      if (!seen.has(v)) out.push({ value: v, label: v, count: 0 });
    }
    return out;
  }, [facets.data?.sold_by, filterState.soldBy]);

  const soldToOptions = useMemo(() => {
    const seen = new Set<string>();
    const out = (facets.data?.sold_to ?? []).map((item) => {
      seen.add(item.value);
      return { value: item.value, label: item.label, count: item.count };
    });
    for (const v of filterState.soldTo) {
      if (!seen.has(v)) out.push({ value: v, label: buyerName(v), count: 0 });
    }
    return out;
  }, [facets.data?.sold_to, filterState.soldTo, buyerName]);

  const soldQuotedOptions = useMemo(() => {
    const counts = new Map<string, number>();
    const inc = (k: string) => counts.set(k, (counts.get(k) ?? 0) + 1);
    for (const row of rows) {
      if (row.sold_quoted_cents === null || row.sold_quoted_cents === undefined) inc("unquoted");
      else if (row.sold_quoted_cents >= 150) inc("high");
      else if (row.sold_quoted_cents >= 80) inc("mid");
      else inc("low");
    }
    const meta: Record<string, { label: string; dot: string }> = {
      high: { label: "High quote ($1.50+)", dot: "bg-good" },
      mid: { label: "Standard quote ($0.80 – $1.49)", dot: "bg-accent" },
      low: { label: "Budget quote (< $0.80)", dot: "bg-muted" },
      unquoted: { label: "No quote stated", dot: "bg-faint" },
    };
    return [...counts.entries()]
      .filter(([, c]) => c > 0)
      .map(([k, count]) => ({
        value: k,
        label: meta[k]?.label ?? k,
        icon: toneDot(meta[k]?.dot ?? "bg-faint"),
        count,
      }));
  }, [rows]);

  const soldPriceOptions = useMemo(() => {
    const counts = new Map<string, number>();
    const inc = (k: string) => counts.set(k, (counts.get(k) ?? 0) + 1);
    for (const row of rows) {
      if (row.sold_unpriced) inc("unpriced");
      else {
        const cents = row.sold_price_cents ?? 0;
        if (cents >= 150) inc("high");
        else if (cents >= 80) inc("mid");
        else inc("low");
      }
      if (underQuote(saleOf(row))) inc("underquote");
    }
    const meta: Record<string, { label: string; dot: string }> = {
      high: { label: "High value ($1.50+)", dot: "bg-good" },
      mid: { label: "Standard ($0.80 – $1.49)", dot: "bg-accent" },
      low: { label: "Budget (< $0.80)", dot: "bg-muted" },
      underquote: { label: "Paid under quote", dot: "bg-warn" },
      unpriced: { label: "Unstated / pending", dot: "bg-faint" },
    };
    return [...counts.entries()]
      .filter(([, c]) => c > 0)
      .map(([k, count]) => ({
        value: k,
        label: meta[k]?.label ?? k,
        icon: toneDot(meta[k]?.dot ?? "bg-faint"),
        count,
      }));
  }, [rows]);

  const soldVerifiedOptions = useMemo(() => {
    const meta: Record<string, { label: string; dot: string }> = {
      verified: { label: "Verified (paid)", dot: "bg-good" },
      waiting: { label: "Pending confirmation", dot: "bg-warn" },
      refused: { label: "Refused / disputed", dot: "bg-bad" },
      blocked: { label: "Blocked by buyer", dot: "bg-bad" },
    };
    const map = new Map((facets.data?.sale_status ?? []).map((o) => [o.value, o.count]));
    return Object.entries(meta)
      .filter(([k]) => (map.get(k) ?? 0) > 0 || filterState.saleStatus.includes(k))
      .map(([value, entry]) => ({
        value,
        label: entry.label,
        icon: toneDot(entry.dot),
        count: map.get(value) ?? 0,
      }));
  }, [facets.data?.sale_status, filterState.saleStatus]);

  const soldWindowOptions = useMemo(() => {
    const counts = new Map<string, number>();
    const inc = (k: string) => counts.set(k, (counts.get(k) ?? 0) + 1);
    const now = Date.now();
    for (const row of rows) {
      if (!row.sold_at) continue;
      const sale = saleOf(row);
      if (sale.verified_at || sale.rejected_at || sale.blocked_at) inc("closed");
      else if (sale.verification_deadline_at) {
        const left = new Date(sale.verification_deadline_at).getTime() - now;
        if (left > 0) inc("open");
        else inc("overdue");
      } else inc("nowindow");
    }
    const meta: Record<string, { label: string; dot: string }> = {
      open: { label: "Inside window (running)", dot: "bg-info" },
      overdue: { label: "Window expired (overdue)", dot: "bg-warn" },
      closed: { label: "Window closed (resolved)", dot: "bg-good" },
      nowindow: { label: "No window set", dot: "bg-faint" },
    };
    return [...counts.entries()]
      .filter(([, c]) => c > 0)
      .map(([k, count]) => ({
        value: k,
        label: meta[k]?.label ?? k,
        icon: toneDot(meta[k]?.dot ?? "bg-faint"),
        count,
      }));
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
      .map(([k, count]) => ({ value: k, label: k, count }));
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
      filterLabel: "Registered",
      filterWidth: 308,
      omitAutoChip: true,
      filterCount:
        filterState.regOutcome.length +
        (filterState.registeredFrom || filterState.registeredTo ? 1 : 0),
      filterTop: () => (
        <DateRangeFilter
          label="Registration date"
          from={filterState.registeredFrom}
          to={filterState.registeredTo}
          onFrom={(v) => setDateField("registered_from", v)}
          onTo={(v) => setDateField("registered_to", v)}
          onQuick={(days) => setQuickRange("registered_from", "registered_to", days)}
        />
      ),
      onClearFilter: () => {
        const next = new URLSearchParams(params);
        next.delete("reg_outcome");
        next.delete("registered_from");
        next.delete("registered_to");
        next.delete("page");
        setParams(next, { replace: true });
      },
      serverFilter: true,
      filterKey: "reg_outcome",
      options: registeredOptions,
      filterValue: (row) => (row.reg_outcome ? [row.reg_outcome] : ["unknown"]),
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
      filterWidth: 300,
      omitAutoChip: true,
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
      filter: viewingSold ? undefined : "multi",
      filterLabel: "Status & Readiness",
      filterWidth: 316,
      omitAutoChip: true,
      filterCount:
        (tabFromParams(params) === "multi" ? selectedStates.length : 0) +
        (viewingSold ? 0 : filterState.blocker.length),
      filterTop: () => (
        <MultiStateFilter
          options={stateOptions}
          selected={selectedStates}
          onChange={(next) => setParams(applyMultiStates(params, next), { replace: true })}
        />
      ),
      onClearFilter: () => {
        let next = new URLSearchParams(params);
        next.delete("blocker");
        next.delete("ready");
        if (tabFromParams(params) === "multi") {
          next = applyMultiStates(next, []);
        }
        next.delete("page");
        setParams(next, { replace: true });
      },
      serverFilter: true,
      filterKey: "blocker",
      options: statusOptions,
      value: (row) => row.availability,
      filterValue: (row) => {
        if (row.availability !== "sellable") return [];
        if (row.ready) return ["ready"];
        return row.blocker ? [row.blocker] : [];
      },
      render: (row) => {
        const isSellable = row.availability === "sellable";
        const waitingTarget = waitingOn(row);

        const readinessPill = waitingTarget ? (
          <Pill
            value={waitingPill(waitingTarget)}
            title={`${
              row.waiting_kind === "twofa_reset"
                ? "Telegram is removing the cloud password."
                : row.waiting_kind === "sessions"
                  ? "Telegram will let the other devices be signed out."
                  : "This row comes back on its own."
            } It becomes sellable on ${new Date(waitingTarget).toLocaleString()}, and the hourly sweep does it — there is nothing to click. A number a buyer may still have goes to Held instead.`}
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
                row.blocker === "flood" && row.flood_until
                  ? `Until ${new Date(row.flood_until).toLocaleString()}. Nothing dials it before then and its exit is not changed — the app asks again on its own, and there is nothing to click.`
                  : undefined,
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
              tone={row.blocker === "other_sessions" || row.blocker === "flood" ? "info" : "warn"}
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
                      ? fateTip(row.disposition)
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
              /* Cut to the column, whole under the pointer: a held number's reason is often the
                 one thing that says a buyer has it (F2). */
              row.held_reason && (
                <Tooltip tip={row.held_reason} whenClipped>
                  <span className="max-w-[140px] truncate text-2xs text-faint">
                    {row.held_reason}
                  </span>
                </Tooltip>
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
      sortable: true,
      serverSort: true,
      filter: "multi",
      filterLabel: "Health & Security",
      filterWidth: 308,
      omitAutoChip: true,
      // `?liveness=` / `?twofa=` / `?stale=` / `?proxy_health=` / `?proxy_provider=`
      serverFilter: true,
      options: healthOptions,
      value: (row) => row.liveness,
      filterValue: (row) => {
        const tags: string[] = [`live:${row.liveness}`];
        if (row.twofa_wall) tags.push("twofa:wall");
        else if (!row.twofa_present) tags.push("twofa:none");
        else if (row.twofa_password_stored) tags.push("twofa:stored");
        else tags.push("twofa:gap");
        tags.push(row.is_stale ? "stale:stale" : "stale:fresh");
        tags.push(`ph:${row.proxy_health ?? "none"}`);
        if (row.proxy_provider) tags.push(`pp:${row.proxy_provider}`);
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
      filterWidth: 296,
      options: worthOptions,
      value: (row) => (row.country_iso ? (best.get(row.country_iso)?.name ?? "") : ""),
      /* Every buyer at the top price and price tier. */
      filterValue: (row) => {
        const tags: string[] = [];
        const entry = row.country_iso ? best.get(row.country_iso) : undefined;
        if (!entry) {
          tags.push(row.country_iso && stale.has(row.country_iso) ? "tier_stale" : "tier_unpriced");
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
        if (!entry) {
          /* A price a run will not route on is not worth: said as stale, never added up. */
          const read = row.country_iso ? stale.get(row.country_iso) : undefined;
          return read ? (
            <Tooltip
              tip={`The newest price for ${row.country_name ?? row.country_iso} was read ${new Date(read).toLocaleString()}, more than six hours ago. A run does not route on a price that old, so it is not counted as worth here. Prices are read again on their own; the Prices page reads them now.`}
            >
              <span className="text-xs text-warn">stale price</span>
            </Tooltip>
          ) : (
            <span className="text-xs text-faint">no price</span>
          );
        }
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
    filterLabel: "Imported",
    filterWidth: 308,
    omitAutoChip: true,
    filterCount:
      filterState.importIds.length +
      (filterState.importedFrom || filterState.importedTo ? 1 : 0),
    filterTop: () => (
      <DateRangeFilter
        label="Imported date"
        from={filterState.importedFrom}
        to={filterState.importedTo}
        onFrom={(v) => setDateField("imported_from", v)}
        onTo={(v) => setDateField("imported_to", v)}
        onQuick={(days) => setQuickRange("imported_from", "imported_to", days)}
      />
    ),
    onClearFilter: () => {
      const next = new URLSearchParams(params);
      next.delete("import_id");
      next.delete("import");
      next.delete("imported_from");
      next.delete("imported_to");
      next.delete("page");
      setParams(next, { replace: true });
    },
    serverFilter: true,
    filterKey: "import_id",
    options: importedOptions,
    filterValue: (row) => (row.import_id ? [String(row.import_id)] : []),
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
    filterWidth: 252,
    omitAutoChip: true,
    serverFilter: true,
    filterKey: "has_notes",
    options: noteOptions,
    filterValue: (row) => [row.notes && row.notes.trim() ? "yes" : "no"],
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
      omitAutoChip: true,
      serverFilter: true,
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
      omitAutoChip: true,
      serverFilter: true,
      options: soldToOptions,
      filterValue: (row) => (row.sold_to ? [row.sold_to] : []),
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
      serverSort: true,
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
      serverSort: true,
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
      // A refused sale's money is not in the total (`paidCents`), as on the Sales page.
      total: (shown) => money(paidTotal(shown.map(soldPaid))),
      render: (row) =>
        // "Nothing was said" is not "nothing was paid" — the same distinction the Sales page
        // draws, in the same words, because it is the same rows underneath. Amber when the
        // buyer credited less than it quoted, as the Sales page paints it.
        row.sold_unpriced ? (
          <NotStated />
        ) : row.sold_rejected_at ? (
          // Struck through, so the row and the total under it say the same thing.
          <Tooltip tip={REFUSED_FIGURE_TIP}>
            <span className="font-mono tabular-nums text-faint line-through">
              {money(row.sold_price_cents ?? 0)}
            </span>
          </Tooltip>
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
      omitAutoChip: true,
      serverFilter: true,
      filterKey: "sale_status",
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
      filterWidth: 308,
      omitAutoChip: true,
      serverFilter: true,
      filterCount: filterState.soldFrom || filterState.soldUntil ? 1 : 0,
      filterCustom: () => (
        <DateRangeFilter
          label="Sold date"
          from={filterState.soldFrom}
          to={filterState.soldUntil}
          onFrom={(v) => setDateField("sold_from", v)}
          onTo={(v) => setDateField("sold_until", v)}
          onQuick={(days) => setQuickRange("sold_from", "sold_until", days)}
        />
      ),
      onClearFilter: () => {
        const next = new URLSearchParams(params);
        next.delete("sold_from");
        next.delete("sold_until");
        next.delete("page");
        setParams(next, { replace: true });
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
            value: tabFromParams(params),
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
              { value: "sellable", label: "Active Stock", count: countForTab("sellable"), tone: stampTone("sellable") },
              ...((mix.unverified ?? 0) > 0
                ? [{ value: "unverified", label: "Unverified", count: countForTab("unverified"), tone: stampTone("unverified") }]
                : []),
              ...((mix.locked_2fa ?? 0) + (dispo.waiting ?? 0) > 0
                ? [
                    {
                      value: TWOFA_WAITING,
                      label: "2FA Waiting",
                      count: countForTab(TWOFA_WAITING),
                      tone: stampTone("locked_2fa"),
                    },
                  ]
                : []),
              ...((mix.held ?? 0) > 0
                ? [{ value: "held", label: "Held", count: countForTab("held"), tone: stampTone("held") }]
                : []),
              ...((mix.offered ?? 0) > 0
                ? [{ value: "offered", label: "Offered", count: countForTab("offered"), tone: stampTone("offered") }]
                : []),
              { value: "sold", label: "Sold", count: countForTab("sold"), tone: stampTone("sold") },
              ...((dispo.frozen ?? 0) + (dispo.banned ?? 0) > 0
                ? [
                    {
                      value: TAB_FROZEN_BANNED,
                      label: "Frozen & banned",
                      count: countForTab(TAB_FROZEN_BANNED),
                      tone: stampTone("frozen"),
                    },
                  ]
                : []),
              ...FATE_TABS.flatMap((fate) =>
                (dispo[fate] ?? 0) > 0
                  ? [{ value: fate, label: FATE_LABEL[fate], count: countForTab(fate), tone: stampTone(fate) }]
                  : [],
              ),
              ...(setAsideGeneric > 0
                ? [{ value: "quarantined", label: "Set aside", count: countForTab("quarantined"), tone: stampTone("quarantined") }]
                : []),
              ...(tabFromParams(params) === "multi"
                ? [{ value: "multi", label: "Multi-state" }]
                : []),
              { value: "", label: "All", count: stats.data?.total },
            ],
  };

  return (
    <Page>
      <PageHeader
        title="Inventory"
        tourId="inventory-header"
        lead={
          <div className="flex items-center gap-2">
            <SearchInput
              value={typedQuery}
              onChange={onTypeQuery}
              placeholder="Search number, name, username or note…"
              className="w-[200px] sm:w-[320px]"
              shortcut="/"
            />
            {sellsHere && running.length > 0 && (
              <Tooltip
                tip={
                  running.length === 1
                    ? `Run #${running[0].id} selling to ${running[0].buyer} (${
                        running[0].offered
                      }/${running[0].candidate_count} offered). Click to open console.`
                    : "Watch all active selling workflows side by side on Live Runs page"
                }
              >
                <button
                  type="button"
                  onClick={() =>
                    running.length === 1 ? openConsole(running[0].id) : navigate("/runs")
                  }
                  className="press inline-flex h-7 items-center gap-1.5 rounded-full border border-accent-line bg-accent-soft pl-2 pr-2.5 text-xs font-semibold text-accent"
                >
                  <span className="h-1.5 w-1.5 rounded-full bg-current" />
                  {running.length === 1 ? `Selling #${running[0].id}` : "Live runs"}
                  <span className="tabular-nums font-mono">
                    {running.length === 1
                      ? `${running[0].offered}/${running[0].candidate_count}`
                      : running.length}
                  </span>
                </button>
              </Tooltip>
            )}
          </div>
        }
        actions={
          <div className="flex items-center gap-1.5">
            <InventoryViewsMenu
              params={params}
              onChange={(next) => setParams(next, { replace: true })}
            />
            <Button
              size="sm"
              variant="ghost"
              onClick={() => window.location.assign(api.accountsExportUrl(query))}
              title="Download all accounts matching the current filters as CSV"
              className="gap-1.5"
            >
              <Icon.Download size={13} {...ICON} />
              <span className="hidden sm:inline">CSV</span>
            </Button>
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
          </div>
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

      {sellsHere && queuedRun !== null && consoleRunId === null && (
        <QueuedRunStrip
          task={queuedTask.data ?? null}
          since={queuedRun.since}
          queued={health.data?.pending_tasks ?? 0}
          cancelling={cancelQueued.isPending}
          onCancel={() => cancelQueued.mutate(queuedRun.taskId)}
          onDismiss={() => setQueuedRun(null)}
        />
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
          {readyRows.length} ready, nothing connected to sell {readyRows.length === 1 ? "it" : "them"}
        </Banner>
      )}

      {/* The unreachable ladder's one question (§260): a week of misses,
          put to a person once, with the evidence — where there used to be a hand-marked *dead*
          per account. The bell's notice opens it with `?review=unreachable`. */}
      <UnreachableReview />

      {/* Numbers for sale that a buyer already has (D263): found by the app, moved by a person.
          The bell's notice opens it with `?review=with-a-buyer`. */}
      <WithABuyerReview />

      {/* 2FA Waiting: the reset, for exactly the rows `cloud_password.reset_eligibility` accepts. */}
      {twofaWaiting && resettable.length > 0 && (
        <Banner
          tone="warn"
          icon={<Icon.Clock size={13} {...ICON} />}
          action={
            <Button
              size="sm"
              loading={bulk.isPending}
              disabled={!inventorySnapshot.canBulkAct}
              onClick={() => bulk.mutate({ action: "reset_2fa", phones: resettable.map((r) => r.phone) })}
              title="Telegram's 7-day cloud-password reset; the hourly sweep promotes each one when its week is up"
            >
              Reset 2FA
            </Button>
          }
        >
          {resettable.length} account{resettable.length === 1 ? "" : "s"} can start the 7-day reset
        </Banner>
      )}

      {/* Frozen & banned: a session recheck, which proves the session and not that a restriction
          has lifted — so the account stays set aside until someone releases it. */}
      {activeDisposition.includes("frozen") && frozenRows.length > 0 && (
        <Banner
          tone="info"
          icon={<Icon.Frozen size={13} {...ICON} />}
          action={
            <Button
              size="sm"
              loading={bulk.isPending}
              disabled={!inventorySnapshot.canBulkAct}
              onClick={() => bulk.mutate({ action: "recover_frozen", phones: frozenRows.map((r) => r.phone) })}
              title="Rechecks the session of each frozen account here; it stays set aside until you release it"
            >
              Recheck
            </Button>
          }
        >
          {FROZEN_BANNER}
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
        <Panel fill flush bodyClassName="p-0">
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
            searchable={false}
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
            onClearAll={() =>
              setParams(clearFilters(params, { keepTab: true }), { replace: true })
            }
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
                {sellsHere && (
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
                )}
                {twofaWaiting && (
                  <Button
                    size="sm"
                    onClick={() => bulk.mutate({ action: "reset_2fa", phones: [...chosen] })}
                    loading={bulk.isPending}
                    disabled={!inventorySnapshot.canBulkAct}
                    title="Telegram's 7-day cloud-password reset for the ticked accounts"
                  >
                    <Icon.Refresh {...ICON} />
                    Reset 2FA (7 days)
                  </Button>
                )}
                {activeDisposition.includes("frozen") && (() => {
                  const frozen = rows.filter((row) => chosen.has(row.phone) && row.disposition === "frozen");
                  return (
                    <Button
                      size="sm"
                      onClick={() => bulk.mutate({ action: "recover_frozen", phones: frozen.map((row) => row.phone) })}
                      loading={bulk.isPending}
                      disabled={!inventorySnapshot.canBulkAct || frozen.length === 0}
                      title={
                        frozen.length
                          ? "Rechecks the session; the account stays set aside until you release it"
                          : "None of the ticked accounts is frozen"
                      }
                    >
                      <Icon.Verify {...ICON} />
                      Recheck session
                    </Button>
                  );
                })()}
                <Dropdown
                  width={230}
                  align="right"
                  // The selection bar floats near the bottom of the table, so a menu opening
                  // downward opens off the end of the window.
                  side="top"
                  trigger={({ open, toggle }) => (
                    <Button
                      size="sm"
                      active={open}
                      onClick={toggle}
                      loading={bulk.isPending}
                      disabled={!inventorySnapshot.canBulkAct}
                      title={inventorySnapshot.canBulkAct ? undefined : SNAPSHOT_PAUSED}
                    >
                      <Icon.More {...ICON} />
                      More
                    </Button>
                  )}
                >
                  {(close) => {
                    /* Which of the ticked rows each action can actually reach, so an item that
                       would be all refusals is offered greyed out with the reason on it. Only
                       rows on screen: a tick is pruned with its row, and this says it again. */
                    const picked = rows.filter((row) => chosen.has(row.phone));
                    const phones = picked.map((row) => row.phone);
                    const run = (action: BulkActionKind) => () => {
                      close();
                      bulk.mutate({ action, phones });
                    };
                    const dialable = picked.filter(canDial);
                    const clearable = picked.filter(canClearAll);
                    const withDevices = picked.filter(canEndSessions);
                    /* Every ticked row that owes a sign-out: a sale whose sign-out never
                       happened, and a held account the buyer received that an emergency stop
                       left signed in (F1). Both are the same resume, one offer at a time. */
                    const unfinished = picked.filter((row) => owedSignOut(row) !== null);
                    return (
                      <div className="py-1">
                        <MenuLabel>{plural(phones.length, "account")}</MenuLabel>
                        <MenuItem
                          icon={<Icon.Refresh {...ICON} />}
                          disabled={!dialable.length}
                          title={
                            dialable.length
                              ? "A new exit in each account's own country, then a re-verify"
                              : "None of these can take a new exit"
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
                        <MenuItem
                          icon={<Icon.LogOut {...ICON} />}
                          disabled={!withDevices.length}
                          title={
                            withDevices.length
                              ? "Every other device signed out; ours keeps working"
                              : "None of these has another device to sign out now"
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
                        <MenuItem
                          icon={<Icon.Link {...ICON} />}
                          disabled={!dialable.length}
                          title="Each its own exit from a connected proxy account, or one typed line for all"
                          onClick={() => {
                            close();
                            setChangingExit(dialable.map((row) => row.phone));
                          }}
                        >
                          Change proxy…
                        </MenuItem>

                        <MenuDivider />
                        {/* Destructive at Telegram, not here: the account stays signed in and
                            as sellable as before. The dialog asks for the word typed out. */}
                        <MenuItem
                          icon={<Icon.Alert {...ICON} />}
                          tone="danger"
                          disabled={!clearable.length}
                          title={
                            clearable.length
                              ? "Photos, name, contacts, chats and other devices — at Telegram"
                              : "None of the ticked accounts can be cleared"
                          }
                          onClick={() => {
                            close();
                            setClearingAll(clearable.map((row) => row.phone));
                          }}
                        >
                          Clear all data
                        </MenuItem>

                        <MenuDivider />
                        <MenuItem
                          icon={<Icon.Pin {...ICON} />}
                          title="Out of every run until released"
                          onClick={run("hold")}
                        >
                          Hold back
                        </MenuItem>
                        <MenuItem
                          icon={<Icon.Play {...ICON} />}
                          title="Back into the pool"
                          onClick={run("release")}
                        >
                          Put back to sellable
                        </MenuItem>
                        {FATE_OPTIONS.map((fate) => (
                          <MenuItem
                            key={fate.key}
                            icon={<Icon.Alert {...ICON} />}
                            title={fate.blurb}
                            onClick={run(fate.key)}
                          >
                            {fate.label}
                          </MenuItem>
                        ))}

                        {/* The one bulk sign-out: sales whose sign-out never completed. It is the
                            only case where a batch revokes credentials — hence the typed phrase. */}
                        {unfinished.length > 0 && (
                          <>
                            <MenuDivider />
                            <MenuItem
                              icon={<Icon.Lock {...ICON} />}
                              tone="danger"
                              title={SIGN_OUT_MANY_TIP}
                              onClick={() => {
                                close();
                                setSigningOutMany(unfinished);
                              }}
                            >
                              Sign out {plural(unfinished.length, "account")} the buyer has
                            </MenuItem>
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
                {sellsHere && (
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
                )}
                <Dropdown
                  width={220}
                  trigger={({ open, toggle }) => (
                    <IconButton size="sm" label="More" active={open} onClick={toggle}>
                      <Icon.More size={14} {...ICON} />
                    </IconButton>
                  )}
                >
                  {(close) => (
                    /* What is only about this one number. The row opens the drawer, the icon to
                       the left sells it by hand (and fetches the login code), and the selection
                       bar verifies and tries fresh exits — none of that is repeated here. */
                    <div className="py-1">
                      <MenuItem
                        icon={<Icon.LogOut {...ICON} />}
                        disabled={!canEndSessions(row)}
                        title={
                          refusedBecause(row) ??
                          (row.sessions_endable_at
                            ? `Possible from ${new Date(row.sessions_endable_at).toLocaleString()}`
                            : "Every other device signed out; ours keeps working")
                        }
                        onClick={() => {
                          close();
                          endSessionsOne.mutate(row.phone);
                        }}
                      >
                        Sign other devices out
                      </MenuItem>
                      <MenuItem
                        icon={<Icon.Link {...ICON} />}
                        disabled={!canDial(row)}
                        title={
                          !row.dialable
                            ? "No API credentials in its sidecar"
                            : row.availability === "offered"
                              ? "Being offered to a buyer right now"
                              : "Its own exit from a connected proxy account, or a typed line"
                        }
                        onClick={() => {
                          close();
                          setChangingExit([row.phone]);
                        }}
                      >
                        Change proxy…
                      </MenuItem>

                      <MenuDivider />
                      {/* Destructive at Telegram, not here: it stays signed in and sellable. */}
                      <MenuItem
                        icon={<Icon.Alert {...ICON} />}
                        tone="danger"
                        disabled={!canClearAll(row)}
                        title={
                          row.availability === "sold"
                            ? "A sold account is not ours to clear"
                            : row.availability === "offered"
                              ? "Being offered to a buyer right now"
                              : (refusedBecause(row) ?? "Photos, name, contacts, chats and other devices — at Telegram")
                        }
                        onClick={() => {
                          close();
                          setClearingAll([row.phone]);
                        }}
                      >
                        Clear all data
                      </MenuItem>

                      <MenuDivider />
                      {row.availability === "held" || row.availability === "quarantined" ? (
                        <MenuItem
                          icon={<Icon.Play {...ICON} />}
                          onClick={() => {
                            close();
                            bulk.mutate({ action: "release", phones: [row.phone] });
                          }}
                        >
                          {row.disposition ? "Put back to sellable" : "Release"}
                        </MenuItem>
                      ) : (
                        <MenuItem
                          icon={<Icon.Pin {...ICON} />}
                          disabled={row.availability === "sold"}
                          onClick={() => {
                            close();
                            bulk.mutate({ action: "hold", phones: [row.phone] });
                          }}
                        >
                          Hold back
                        </MenuItem>
                      )}
                      {/* Didn't sell? The drawer's five fates, on rows that could still sell. */}
                      {canSellByHand(row) &&
                        FATE_OPTIONS.map((fate) => (
                          <MenuItem
                            key={fate.key}
                            icon={<Icon.Alert {...ICON} />}
                            title={fate.blurb}
                            onClick={() => {
                              close();
                              bulk.mutate({ action: fate.key, phones: [row.phone] });
                            }}
                          >
                            {fate.label}
                          </MenuItem>
                        ))}

                      {/* A sale whose sign-out never completed: re-runs that settlement step,
                          through the same confirm token, archive and safety window. */}
                      {owedSignOut(row) !== null && (
                        <>
                          <MenuDivider />
                          <MenuItem
                            icon={<Icon.Lock {...ICON} />}
                            tone="danger"
                            title={SIGN_OUT_TIP}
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
            filterPanel={false}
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
                    <Button
                      size="sm"
                      onClick={() =>
                        setParams(
                          clearFilters(params, { keepTab: activeFilterCount(params) > 0 }),
                          { replace: true },
                        )
                      }
                    >
                      {activeFilterCount(params) > 0 ? "Clear filters" : "Show all accounts"}
                    </Button>
                  ) : undefined
                }
              />
            }
            toolbar={
              onAServer ? undefined : (
                <div className="flex flex-wrap items-center gap-2">
                  <span className="flex items-center gap-1.5">
                    <span className="text-xs text-faint">Rows</span>
                    <RowsPerPage
                      value={pageSize}
                      onChange={(next) => {
                        const search = new URLSearchParams(params);
                        search.set("size", String(next));
                        search.delete("page");
                        setParams(search, { replace: true });
                      }}
                    />
                  </span>
                  <span aria-hidden="true" className="h-3.5 w-px bg-line" />
                  <PageStepper
                    always
                    firstLast
                    page={page}
                    pages={accounts.isPlaceholderData ? undefined : pages ?? undefined}
                    onPage={(next) => patch("page", String(next))}
                  />
                </div>
              )
            }
            footer={({ visible, selected: ticked }) => {
              const selectedRows = rows.filter((row) => ticked.has(row.phone));
              const hasSelection = selectedRows.length > 0;
              const targetRows = hasSelection ? selectedRows : visible;
              const isReady = !!accounts.data && !accounts.isPlaceholderData;
              const range =
                isReady && total !== undefined ? (
                  <span className="text-xs font-medium text-muted">
                    <PageRange page={page} pageSize={pageSize} total={total} unit="account" />
                  </span>
                ) : (
                  <span className="text-xs text-faint">—</span>
                );

              const leftCluster = (
                <div className="flex flex-wrap items-center gap-2.5">
                  <StatusIndicator />
                  <span aria-hidden="true" className="hidden h-3.5 w-px bg-line sm:inline-block" />
                  {range}
                  {hasSelection ? (
                    <span className="inline-flex h-5 items-center rounded-control border border-accent-line bg-accent-soft px-1.5 font-mono text-2xs font-semibold text-accent">
                      {selectedRows.length} selected
                    </span>
                  ) : visible.length !== rows.length ? (
                    <span className="inline-flex h-5 items-center rounded-control border border-line bg-sunken px-1.5 font-mono text-2xs text-muted">
                      {visible.length} shown
                    </span>
                  ) : (
                    isReady &&
                    !viewingSold &&
                    readyRows.length > 0 && (
                      <span className="hidden items-center gap-1 rounded-control bg-good-soft px-1.5 py-0.5 font-mono text-2xs font-medium text-good md:inline-flex">
                        <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-good" />
                        {readyRows.length} ready
                      </span>
                    )
                  )}
                </div>
              );

              const pagerCluster = onAServer ? (
                <div className="flex flex-wrap items-center gap-2">
                  <span className="flex items-center gap-1.5">
                    <span className="text-xs text-faint">Rows</span>
                    <RowsPerPage
                      value={pageSize}
                      onChange={(next) => {
                        const search = new URLSearchParams(params);
                        search.set("size", String(next));
                        search.delete("page");
                        setParams(search, { replace: true });
                      }}
                    />
                  </span>
                  <span aria-hidden="true" className="h-3.5 w-px bg-line" />
                  <PageStepper
                    always
                    firstLast
                    page={page}
                    pages={accounts.isPlaceholderData ? undefined : pages ?? undefined}
                    onPage={(next) => patch("page", String(next))}
                  />
                </div>
              ) : null;

              if (viewingSold) {
                const quoted = targetRows.reduce((sum, row) => sum + (row.sold_quoted_cents ?? 0), 0);
                // Refused sales stay out of *Paid*, as the column's own total leaves them out.
                const paid = paidTotal(targetRows.map(soldPaid));
                return (
                  <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
                    {leftCluster}
                    {pagerCluster}
                    <div className="flex flex-wrap items-center justify-end gap-x-4 gap-y-1 font-mono tabular-nums">
                      <span className="flex items-baseline gap-1.5">
                        <span className="font-sans text-xs text-faint">
                          {hasSelection ? `Quoted (${targetRows.length})` : "Quoted"}
                        </span>
                        <span className="text-base font-semibold text-muted">
                          {isReady ? money(quoted) : "—"}
                        </span>
                      </span>
                      <span aria-hidden="true" className="h-3.5 w-px bg-line" />
                      <span className="flex items-baseline gap-1.5">
                        <span className="font-sans text-xs text-faint">
                          {hasSelection ? `Paid (${targetRows.length})` : "Paid"}
                        </span>
                        <span className="text-base font-semibold text-ink">
                          {isReady ? money(paid) : "—"}
                        </span>
                      </span>
                    </div>
                  </div>
                );
              }

              const worth = targetRows.reduce(
                (sum, row) => sum + (row.country_iso ? (best.get(row.country_iso)?.cents ?? 0) : 0),
                0,
              );
              /* Counted out of the worth, and said beside it: a stale price is not money (F). */
              const staleRows = targetRows.filter(
                (row) => row.country_iso && !best.has(row.country_iso) && stale.has(row.country_iso),
              ).length;

              return (
                <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
                  {leftCluster}
                  {pagerCluster}
                  <div className="flex flex-wrap items-center justify-end gap-x-3 gap-y-1 font-mono tabular-nums">
                    <span className="flex items-baseline gap-1.5">
                      <span className="font-sans text-xs text-faint">
                        {hasSelection
                          ? `Worth (${targetRows.length})`
                          : visible.length !== rows.length
                            ? `Worth (${visible.length} shown)`
                            : "Worth"}
                      </span>
                      <span className={cx("text-base font-semibold", worth > 0 ? "text-good" : "text-ink")}>
                        {isReady ? money(worth) : "—"}
                      </span>
                    </span>
                    {isReady && staleRows > 0 && (
                      <Tooltip tip="Their newest prices are more than six hours old. A run does not route on a price that old, so they are not counted in the worth.">
                        <span className="rounded-control bg-warn-soft px-1.5 py-0.5 font-sans text-2xs font-medium text-warn">
                          {plural(staleRows, "stale price", "stale prices")}
                        </span>
                      </Tooltip>
                    )}
                  </div>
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
          onSell={
            sellsHere
              ? (row) => {
                  setOpenPhone(null);
                  setSelling(row);
                }
              : undefined
          }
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

      {sellsHere && selling && (
        <ManualSellDrawer
          account={selling}
          defaultBuyer={selling.country_iso ? best.get(selling.country_iso)?.buyer : undefined}
          onClose={() => setSelling(null)}
        />
      )}

      {sellsHere &&
        ((sellingBatch && sellingBatch.length > 0) || (consoleRunId !== null && !Number.isNaN(consoleRunId))) && (
        <SellSelectionModal
          phones={sellingBatch ?? []}
          initialRunId={consoleRunId ?? undefined}
          canSubmit={inventorySnapshot.canBulkAct}
          /* The buyer this page already names as best for the ticked rows.
             Computed from the same `best` map the Worth column renders, so the modal cannot
             open on a different buyer than the one every row just recommended — which is
             what happened when both pay the same and each screen broke the tie its own way. */
          preferBuyer={
            (() => {
              if (!sellingBatch || sellingBatch.length === 0) return undefined;
              const totals = new Map<string, number>();
              for (const row of rows) {
                if (!sellingBatch.includes(row.phone) || !row.country_iso) continue;
                const top = best.get(row.country_iso);
                if (top) totals.set(top.buyer, (totals.get(top.buyer) ?? 0) + top.cents);
              }
              return [...totals.entries()].sort((a, b) => b[1] - a[1])[0]?.[0];
            })()
          }
          onClose={() => {
            setSellingBatch(null);
            if (consoleRunId !== null) {
              setMinimized((ids) => ids.filter((id) => id !== consoleRunId));
              openConsole(null);
            }
          }}
          onMinimize={() => {
            if (consoleRunId !== null) {
              setMinimized((ids) => (ids.includes(consoleRunId) ? ids : [...ids, consoleRunId]));
            }
            setSellingBatch(null);
            openConsole(null);
          }}
          onStartAnother={() => {
            if (consoleRunId !== null) {
              setMinimized((ids) => (ids.includes(consoleRunId) ? ids : [...ids, consoleRunId]));
            }
            openConsole(null);
            setSellingBatch(null);
            setSelected(new Set());
            toast.success(
              "Pick the next set",
              "Tick the next set and press Sell; it uses a different connected account",
            );
          }}
          onUpdatePhones={(pruned) => {
            if (!sellingBatch) return;
            const kept = new Set(pruned);
            const dropped = sellingBatch.filter((phone) => !kept.has(phone));
            setSellingBatch(pruned);
            setSelected((current) => {
              const next = new Set(current);
              for (const phone of dropped) next.delete(phone);
              return next;
            });
          }}
          onStarted={(newId) => {
            setSelected(new Set());
            setSellingBatch(null);
            if (newId) {
              openConsole(newId);
            }
          }}
          /* Put away while its run is still queued: this page follows the task from here. */
          onQueued={(taskId, since) => setQueuedRun({ taskId, since })}
        />
      )}

      {/* ---- what is put away ------------------------------------------------
          Bottom right, clear of the selection bar (bottom centre) and the status strip. One
          pill per minimised run: the buyer, how far through, and a click back in. Without it
          "minimise" is just a second word for close. */}
      {minimized.filter((id) => id !== consoleRunId).length > 0 && (
        <div className="fixed bottom-12 right-4 z-40 flex flex-col items-end gap-1.5">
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

      {releaseAsk && releaseAsk.skips.length > 0 && (() => {
        const question = releaseQuestion(releaseAsk.skips, releaseAsk.move);
        return (
          <ConfirmDialog
            title={question.title}
            tone="danger"
            body={
              <div className="space-y-2">
                <ul className="space-y-0.5 font-mono text-sm text-ink">
                  {question.lines.map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
                <p className="text-muted">{question.meaning}</p>
              </div>
            }
            confirmLabel={question.confirm}
            cancelLabel={question.keep}
            loading={releaseFromABuyer.isPending}
            disabled={!inventorySnapshot.canBulkAct}
            onConfirm={() => releaseFromABuyer.mutate(releaseAsk)}
            onCancel={() => setReleaseAsk(null)}
          />
        );
      })()}

      {signingOut && owedSignOut(signingOut) !== null && (() => {
        const owed = owedSignOut(signingOut)!;
        const who = buyerName(owed.buyerKey ?? "") || "The buyer";
        return (
          <ConfirmDialog
            title="Sign this account out?"
            icon={<Icon.Lock size={16} {...ICON} />}
            tone="danger"
            body={
              <>
                <span className="font-mono">+{signingOut.phone}</span> is signed out of Telegram.{" "}
                <strong>{SIGN_OUT_ENDS}</strong>
                <span className="mt-2 block text-muted">
                  {owed.sold
                    ? `It is the step this sale never completed — ${who} will not confirm the money while our own session is live.`
                    : `${who} received it, and the run stopped before signing it out. ${who} will not confirm the money while our own session is live; the sale is written first, as on the buyer's receipt.`}{" "}
                  {SIGN_OUT_KEEPS}
                </span>
              </>
            }
            confirmLabel="Sign it out"
            cancelLabel="Leave it signed in"
            loading={signOut.isPending}
            onConfirm={() => signOut.mutate(owed.offerId)}
            onCancel={() => setSigningOut(null)}
          />
        );
      })()}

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
                <strong>{signingOutMany.length}</strong> account
                {signingOutMany.length === 1 ? " is" : "s are"} signed out of Telegram. Our
                session on each ends there for good. <strong>This cannot be undone.</strong>
              </p>
              <p className="text-muted">
                Each is with its buyer, and the sign-out is the step it never reached — a buyer
                will not confirm the money while our own session is live on the number. Each is
                archived and hash-verified first, and its session file is kept: it no longer signs in.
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
            signOutMany.mutate(signingOutMany.map((row) => owedSignOut(row)!.offerId))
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
    // The board's own rule: fast while any run is still moving, a stopped one until it ends.
    refetchInterval: (query) => runsPollMs(query.state.data ?? [], 3000),
    select: (rows) => rows.find((entry) => entry.id === runId),
  });
  const card = run.data;
  /* How it ended, in its tone (F13): a green tick on every run that was no longer live drew a
     failed run as a success. A run the board does not carry is not thereby live either; a
     spinner for ever was the answer before that. */
  const mark = pillMark(card);
  const total = card ? Math.max(card.candidate_count, card.offered, card.done) : 0;

  return (
    <div className="float flex items-center gap-2 rounded-full py-1 pl-2.5 pr-1.5 text-sm">
      <Tooltip tip="Open the console for this run again">
        <button
          type="button"
          onClick={onOpen}
          className="press flex items-center gap-2 text-ink"
        >
          {mark === "moving" ? (
            <Icon.Spinner size={11} {...ICON} className="animate-spin text-accent" />
          ) : mark === "failed" ? (
            <Icon.Fail size={11} {...ICON} className="text-bad" />
          ) : mark === "finished" ? (
            <Icon.Ok size={11} {...ICON} className="text-good" />
          ) : (
            <Icon.Minus size={11} {...ICON} className="text-muted" />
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
  // `registered` is every imported number's ordinary outcome; a stamp on every row says nothing.
  if (!value || value === "registered") return null;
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
  const stuck = stuckWords(row);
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
            className={cx("h-1.5 w-1.5 shrink-0 rounded-full", proxyTone)}
          />
          <ProviderBadge provider={provider} />
        </span>
      </Tooltip>
      <span className="truncate text-sm text-muted">
        {stuck ? (
          /* A row whose last dial never reached Telegram's answer (`stuckWords.ts`). A wait
             Telegram named is said apart from *unreachable* (review T3) — that is the word that
             sends a person to Fresh exit, the one thing such a row must not be given — and a row
             the app is mending by itself says when it tries again (D175), so nobody mends by
             hand what is already being mended. */
          <Tooltip tip={stuck.tip}>
            <span className={stuck.tone === "info" ? "text-info" : "text-warn"}>{stuck.text}</span>
          </Tooltip>
        ) : row.verify_result === "wrong_number" ? (
          /* The session signs in — as a different number than this row's (review I7). The
             note on the row names both. */
          <Tooltip tip="Telegram says this session signs in as a different number than the one it is saved under, so it is not sold under this one. The note on the row names both numbers.">
            <span className="text-warn">another number</span>
          </Tooltip>
        ) : row.last_verified_at ? (
          <>
            proved <RelativeTime value={row.last_verified_at} />
            {row.is_stale && (
              <span className="ml-1.5 rounded-sm bg-warn-soft px-1 py-px text-2xs font-semibold text-warn">stale</span>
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
