/**
 * Sales — the money, defensibly.
 *
 * The date range is always visible and always applied; the predecessor hid history behind a
 * config date and nobody noticed (**C8**).
 *
 * Quoted and paid sit side by side. A buyer that quotes $0.65 and credits $0.40 is a fact
 * worth seeing rather than absorbing, and this screen is the only place it becomes visible.
 *
 * The Δ column that used to carry that was removed on 2026-08-31 as a third money column
 * for one subtraction. What it signalled did not go with it: a shortfall still paints the
 * **Paid** figure amber, still warms the whole row, and is still counted by the *Paid under
 * quote* tile above — so the fact is on screen three ways without a column of its own.
 *
 * The **Window** column is the other half of the money: what the buyer said it would take.
 * Until it closes, a paid figure is a promise rather than a balance.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type SaleRow } from "../../api/client";
import { accountName, effectiveDefault } from "../profile/accounts";
import { useToast } from "../../components/toast";
import { AreaLine, HBars } from "../../components/charts";
import {
  NotStated,
  SaidCell,
  VerifiedPill,
  Window,
  saidWord,
  sourceWord,
  underQuote,
  verifiedWord,
  windowSort,
  type SaleLike,
} from "../../components/sale";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { Composition, NextDue, Reasons, change, periodWords } from "./tiles";
import {
  Button,
  CountryCell,
  EmptyState,
  Field,
  Flag,
  Grid,
  IconButton,
  IdentityCell,
  Modal,
  Page,
  PageFill,
  PageHeader,
  Panel,
  PhoneCell,
  Progress,
  RelativeTime,
  Segmented,
  dayLabel,
  timeLabel,
  SkeletonChart,
  Stat,
  cx,
  money,
  problemOf,
  selectClass,
  textareaClass,
  useTicker,
} from "../../components/ui";
import { Tooltip } from "../../components/tooltip";

const RANGES = [
  // A rolling 24 hours, which is the window an operator checks after a run: TG-Lion credits
  // eighteen hours after the receipt, so "did last night's batch get paid" does not fit inside
  // a calendar day.
  { value: "1", label: "24h" },
  { value: "3", label: "3d" },
  { value: "7", label: "7d" },
  { value: "30", label: "30d" },
  { value: "90", label: "90d" },
  { value: "3650", label: "All" },
] as const;

const DAY_MS = 86_400_000;

/** One label gutter for both halves of *By buyer, and by country*.
 *
 *  They are two charts in one panel, divided by a hairline, and that invites the eye to
 *  compare a bar in the top half against a bar in the bottom one. They had 78 and 62, so
 *  the two sets of bars began sixteen pixels apart and no comparison across the rule was
 *  honest. One number, and the widest label of either half decides it — the country half
 *  needs room for a flag and the word *Unknown*, the buyer half for "NewOne Receiver". */
const RANK_LABEL_WIDTH = 92;

/** A sale whose buyer confirmed it without naming an amount.
 *
 *  BOT - STAR's credit is "🎉 Congratulations, number +… confirmed" and nothing else — the
 *  offer was on an inline button, which never reaches the message record. `price_cents` is 0
 *  because there is no figure to put there, not because the sale was worth nothing, and the
 *  two must not read the same on a page about money. */
const unpriced = (row: SaleRow) => row.price_source === "unstated";

/** What each tab asks the server for. `all` and `unstated` name no status — the first wants
 *  every state, and the second is a question about the *price*, not the state, so it rides on
 *  `priced` instead and can hold a verified sale and a waiting one at once.
 *
 *  The keys are what the operator reads (`waiting`, since 2026-09-10 — see `verifiedWord`);
 *  the values are the API's, which still says `pending` and is a contract, not a word on a
 *  screen. */
const STATUS_PARAM: Record<string, string | undefined> = {
  all: undefined,
  verified: "verified",
  waiting: "pending",
  refused: "rejected",
  unstated: undefined,
};

/** The sale as both screens read it (D66). The net figure is what it earned (B19). */
const saleLikeOf = (row: SaleRow): SaleLike => ({
  ...row,
  price_cents: row.net_cents,
  unpriced: unpriced(row),
});

export function SalesPage() {
  useTicker(60_000);

  /* 3d, not 30d. A run is checked the morning after it happened: TG-Lion credits eighteen
     hours after the receipt, so three days covers last night and the two before it while
     keeping the table short enough to read every row. A month opens on 82 rows of mostly
     settled history, which is a report rather than a working view. */
  /* Opens on **three days** again (2026-09-06, §169, at the operator's request). §141 had
   * moved it to *All* so the page read as the record rather than an empty ledger; the
   * operator checks this page the morning after a run, and three days is that question.
   * *All* is one click away at the right, and every window still says what it costs. */
  const [range, setRange] = useState<string>("3");
  /* Which slice of the window the table shows.
   *
   * Not a Filters panel — that came off this page at the operator's request and stays off.
   * This is one control for the split the tiles above it now draw: each tile names a
   * population, and a number you cannot open is a number you have to take on trust. It
   * filters the rows already loaded, so it is instant and cannot disagree with the tiles —
   * both describe the same window, and only the tiles ever describe money. */
  /* Opens on *All*. §169 opened it on *Not stated* at the operator's request, and the table
     came up blank: the sales that name no amount are BOT - STAR's, read out of its chat, and
     they name no account either — so with the picker on the connected account (its own
     default) that slice is empty by construction. The operator asked for it fixed. */
  const [show, setShow] = useState<"all" | "verified" | "waiting" | "refused" | "unstated">(
    "all",
  );
  /* Whose sales — the one scope this page has (§159).

     It had two: an account picker drawn only when more than one account was *connected*, and
     an "Every sale / Sold by this app" pair of segments drawn when it was not. On the operator's
     machine the old account had been signed out rather than deleted, so its 744 sales still
     counted as "sold by this app" (the offer names a row the app still holds), the picker was
     hidden (one account connected), and the footer said "64 sold by this app" about a different
     thing (`source = app`). Three true numbers, two of them under the same words.

     One control now: the account. `null` is "the operator has not chosen on this screen", which
     is not the same as "" — deliberately every account — so following the connected account
     and overriding it stay distinguishable. `none` is the sales traceable to no account. */
  const [pickedAccount, setPickedAccount] = useState<string | null>(null);
  const sellers = useQuery({ queryKey: ["sellers"], queryFn: api.sellers });
  const accounts = sellers.data ?? [];
  const followed = effectiveDefault(accounts);
  const account = pickedAccount ?? followed?.phone ?? "";
  /* "All Accounts" is every account the app holds — `here` — never the API's omitted shape.
     Omitted meant *every sale on the books*, and on this machine that is 905 against the 126
     sold through the one connected account: the other 779 went through Telegram accounts
     the operator has since deleted from the app, and their offers name nobody. The operator
     opened *All Accounts*, saw them, and asked why (§175): only the accounts this app holds
     belong on this page. The API still serves the rest with `seller` omitted or `none`. */
  const seller = account || "here";
  const [reconciling, setReconciling] = useState(false);
  const queryClient = useQueryClient();
  const toast = useToast();

  const refresh = () =>
    ["sales", "sales-summary", "dashboard", "notifications"].forEach((key) =>
      queryClient.invalidateQueries({ queryKey: [key] }),
    );

  const verify = useMutation({
    mutationFn: (saleId: number) => api.verifySale(saleId),
    onSuccess: () => {
      refresh();
      toast.success("Marked verified", "The money is confirmed against this sale.");
    },
    onError: (error) => toast.error("Could not mark that", problemOf(error)?.detail),
  });
  // The way back. Marking money confirmed is a claim about the buyer's balance, and the only
  // way to withdraw one used to be the database.
  const unverify = useMutation({
    mutationFn: (saleId: number) => api.unverifySale(saleId),
    onSuccess: () => {
      refresh();
      toast.success("Back to waiting", "The verification was cleared. The sale itself is unchanged.");
    },
    onError: (error) => toast.error("Could not mark that", problemOf(error)?.detail),
  });
  const days = Number(range);
  /* The window's start moves on with the page's minute ticker. Fixed at the first render, the
     window grew for as long as the page stayed open while the period before it stayed exactly
     `days` long, and the ▲/▼ compared a day and a half with a day (§271). No query key carries
     it — each fetch (an event, a focus, a verify) asks with the minute's start, the window and
     the one before it alike — so rows on screen do not refetch because a minute passed. */
  const minute = Math.floor(Date.now() / 60_000);
  const from = useMemo(
    () => new Date(minute * 60_000 - days * DAY_MS).toISOString(),
    [days, minute],
  );

  // One page, and the server does the narrowing.
  //
  // Two earlier versions of this were both wrong in the same place. The first fetched a
  // single page at the 200-row cap and ignored `total`, so past 200 sales every tile was
  // computed from a slice with nothing on screen to say so. The second fixed that by fetching
  // *every* page into the browser — correct, and a megabyte and five round trips to draw
  // thirty chart points.
  //
  // Neither was needed. `/sales` has always taken `status` and `priced`, and `/sales/summary`
  // already answers every tile over the whole window; the chart is a `daily` series now. So
  // the table asks for the rows it is showing, and the figures above it come from the server
  // that can see all of them.
  // Paged. `/sales` caps a page at 200 and this asked for one page, so a ninety-day window
  // of 905 sales drew 200 rows titled "200 sales" under a tile reading 905, with column
  // totals over the 200 and nothing on screen saying more existed.
  const sales = useInfiniteQuery({
    queryKey: ["sales", days, account, show],
    queryFn: ({ pageParam }) =>
      api.sales({
        from_: from,
        page: pageParam,
        page_size: 200,
        seller,
        status: STATUS_PARAM[show],
        priced: show === "unstated" ? "unstated" : undefined,
      }),
    initialPageParam: 1,
    getNextPageParam: (last) =>
      last.page * last.page_size < last.total ? last.page + 1 : undefined,
  });
  const summary = useQuery({
    queryKey: ["sales-summary", days, account],
    queryFn: () => api.salesSummary({ from_: from, seller }),
  });
  /* Every choice the picker offers, with its count — computed by the server over the whole
     window regardless of the scope, so the numbers on the options do not move when one is
     chosen. Accounts with nothing in the window are still offered, at zero. */
  const byAccount = summary.data?.by_account ?? [];
  const quiet = accounts.filter((row) => !byAccount.some((entry) => entry.phone === row.phone));
  const buyers = useQuery({ queryKey: ["buyers", false], queryFn: () => api.buyers() });

  /** A buyer's own name for its key, falling back to the key while the list is loading or
   *  when a sale names a buyer that has since been removed. */
  const buyerName = useCallback(
    (key: string) => buyers.data?.find((b) => b.key === key)?.display_name ?? key,
    [buyers.data],
  );

  // Already narrowed by the server, and by the same definitions the tiles are counted with
  // (`_status_clause` serves both) — which is what stops the tile and the table disagreeing.
  const rows = useMemo(() => sales.data?.pages.flatMap((page) => page.items) ?? [], [sales.data]);
  const totalRows = sales.data?.pages[0]?.total ?? rows.length;

  const daily = useMemo(() => {
    // One bucket per day, capped so the axis stays readable — stated rather than silently
    // drawing a month of a ninety-day range.
    //
    // Never fewer than two. The buckets are *calendar* days and the window is a *rolling* one,
    // so 24h reaches back into yesterday: with a single bucket a sale from twenty hours ago is
    // counted in every total on the page and drawn nowhere, which is the chart disagreeing
    // with the tile beside it.
    //
    // The totals come from the server now (`summary.daily`, net of adjustments) rather than
    // from every row in the window: the buckets are the same UTC calendar days the browser was
    // slicing out of `sold_at` itself.
    const buckets = Math.min(Math.max(days, 2), 30);
    const totals = new Map<string, number>();
    for (const point of summary.data?.daily ?? []) totals.set(point.day, point.net_cents);
    const points = [];
    for (let index = buckets - 1; index >= 0; index--) {
      const date = new Date(Date.now() - index * DAY_MS);
      const key = date.toISOString().slice(0, 10);
      points.push({
        // UTC, like the key and the server's buckets: at UTC+6 between midnight and six the
        // local date is already tomorrow, and every bar was labelled a day late.
        label: `${date.getUTCDate()}`,
        value: totals.get(key) ?? 0,
        hint: date.toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: "UTC" }),
      });
    }
    return points;
  }, [summary.data?.daily, days]);

  // `unpriced` still marks the rows in the table (the *paid* column prints "not stated"
  // rather than $0.00); the counting moved to the summary, which does it over the whole
  // window instead of the rows this page happens to have loaded.

  // Every one of these used to be computed from the rows this page had loaded, which is the
  // reason it loaded all of them. They come from the server now, over the whole window and by
  // the same definitions the table filter uses (`_status_clause` serves both) — so a tile and
  // the rows behind it can no longer disagree, which was the failure they were guarding
  // against by loading everything in the first place.
  // `shortfall_count`, `shortfall_cents` and `quoted_count` are still on the summary and are
  // no longer read here: the tile that showed them went in §199 (its answer was always
  // $0.00). A sale credited under its quote is still marked — its row warms and its **Paid**
  // figure prints amber, `underQuote` below — which is where it is worth seeing.
  // Inside the window is not the same as overdue, and both were counted as "pending".
  // A sale past its deadline is the one that needs a person; a sale still inside it is
  // just money that has not landed yet. Blocked is its own bucket and in neither: a sale the
  // buyer will not verify while our session is live is waiting on our sign-out, not on the
  // clock, and calling it overdue points the operator at the buyer instead of at the fix.
  const overdue = summary.data?.overdue_count ?? 0;
  const pending = Math.max(0, (summary.data?.pending_count ?? 0) - overdue);

  /* What the tiles compare against, and what they draw under their figures (§266).
     The same length of time just before this window — the question an operator asks of any
     number on a money page is *is that more or less than usual* — and never for *All*, which
     has no period before it. */
  const period = periodWords(days);
  const previous = useQuery({
    queryKey: ["sales-summary", "before", days, account],
    queryFn: () =>
      api.salesSummary({
        from_: new Date(Date.parse(from) - days * DAY_MS).toISOString(),
        to: from,
        seller,
      }),
    enabled: period !== null,
  });
  /* The sales still waiting, for the Waiting tile's clocks, and the refused ones for the
     Refused tile's reasons. Each is the very query the table runs when that slice is open —
     same key, same answer — so a tile's detail and the rows behind it cannot disagree, and
     opening the slice after reading the tile costs nothing. Asked only when there is
     something to ask about. */
  const waitingRows = useQuery({
    queryKey: ["sales", days, account, "waiting"],
    queryFn: () =>
      api.sales({ from_: from, page_size: 200, seller, status: STATUS_PARAM.waiting }),
    enabled: (summary.data?.pending_count ?? 0) > 0,
  });
  const refusedRows = useQuery({
    queryKey: ["sales", days, account, "refused"],
    queryFn: () =>
      api.sales({ from_: from, page_size: 200, seller, status: STATUS_PARAM.refused }),
    enabled: (summary.data?.rejected_count ?? 0) > 0,
  });
  const s = summary.data;
  /** The figures could not be read. A tile says so rather than a zero — *Refused: None*, in
   *  green, was good news about something nobody knew (§271). */
  const unread = !s && summary.isError;
  const before = period ? previous.data : undefined;
  // `verified_cents` is already net of corrections — the server sums `ledger.net_sql()`,
  // price plus the sale's adjustments. Adding `adjustments_cents` on top counted every
  // correction twice: a $0.60 sale corrected +$0.40 read $1.40 on this tile.
  const verifiedCents = s?.verified_cents ?? 0;
  // The server's four buckets are disjoint: verified, waiting, blocked on our sign-out, refused.
  // Blocked used to keep a sale the operator had since marked verified, so the agreed total
  // counted that sale twice (§271); the server leaves it out of *blocked* now.
  const blockedOnly = s?.blocked_count ?? 0;
  const agreedCents = verifiedCents + (s?.pending_cents ?? 0) + (s?.blocked_cents ?? 0);
  const pricedVerified = (s?.verified_count ?? 0) - (s?.unpriced_verified_count ?? 0);
  const average = pricedVerified > 0 ? Math.round((s?.verified_cents ?? 0) / pricedVerified) : null;
  const confirmedShare = s && s.count > 0 ? Math.round((s.verified_count / s.count) * 100) : 0;
  const refusedShare = s && s.count > 0 ? Math.round((s.rejected_count / s.count) * 100) : 0;
  /** A tile opens its slice of the table below; the open one pressed again goes back to all. */
  const openSlice = (slice: typeof show) =>
    setShow((current) => (current === slice && slice !== "all" ? "all" : slice));

  /* No column filters, and so no **Filters** button — removed at the operator's request.
     Nothing this table filtered by needed a panel to reach. Country, Buyer, Verified and
     Source were `select` filters over four columns that are already sortable and already
     searchable: the box to the left matches a number, a buyer or a country, the account picker
     above narrows to one seller, and the range control narrows the period. A panel offering to
     narrow a three-day window further was a fifth way to hide rows on a screen whose job is
     showing all of them.

     `filter:` declarations are what `DataTable` counts to decide whether to draw the button,
     so they come off the columns rather than the button coming off the table — every other
     table keeps its own. */
  const columns: Column<SaleRow>[] = [
    {
      key: "when",
      header: "Sold",
      width: "168px",
      sortable: true,
      value: (row) => row.sold_at,
      // The same two-line cell the Imports history uses, for the same reasons. "16h ago" alone
      // is what the eye reads when scanning for the newest and useless for anything else: two
      // sales 20 hours apart both read "1d ago", and a row cannot be matched against the
      // buyer's own chat without a clock. Three facts, two lines, one column.
      render: (row) => (
        <Tooltip tip={new Date(row.sold_at).toLocaleString()}>
          <span
            className="flex flex-col leading-tight"
          >
            <span className="text-ink">{dayLabel(row.sold_at)}</span>
            <span className="text-xs text-faint">
              <span className="font-mono tabular-nums">{timeLabel(row.sold_at)}</span>
              {" · "}
              <RelativeTime value={row.sold_at} />
            </span>
          </span>
        </Tooltip>
      ),
    },
    {
      key: "phone",
      header: "Number",
      // The same cell Inventory uses, for the same reason: a number you cannot reveal is a
      // number you cannot check against the buyer's chat, and a number you cannot copy has
      // to be retyped. It was a plain masked span here — read-only in the one place the
      // operator goes to reconcile money against a conversation.
      //
      // The tone follows this table's own question rather than Inventory's: is the money
      // confirmed. Verified reads good, refused bad, still-waiting warn.
      width: "184px",
      pin: true,
      required: true,
      sortable: true,
      // Filtered and sorted on the number that is actually on screen. It was the masked
      // string, which no longer matches anything the eye can see — and a search box labelled
      // "Number, buyer or country" that cannot find a number you are looking straight at is
      // worse than no search at all.
      value: (row) => row.phone,
      render: (row) => (
        <IdentityCell
          mark={<Icon.Phone size={12} {...ICON} />}
          tone={row.verified_at ? "good" : row.rejected_at ? "bad" : "warn"}
          // Shown in full, with the `+`, rather than masked behind a click.
          //
          // Masking earns its place on Inventory, where the table is a working list of live
          // credentials read over a shoulder. A sale is a finished record of a number that
          // has already left, and this is the page where it gets matched against a line in a
          // buyer's chat — where it appears as `+34600333214`. Half a number cannot be
          // matched against anything, and clicking 456 rows to read them is not a workflow.
          // The copy button still copies the same E.164 string.
          primary={<PhoneCell phone={row.phone} masked={row.phone_masked} reveal />}
        />
      ),
    },
    {
      key: "country",
      header: "Country",
      // Flag · name · dial code, as Inventory shows it. The dial was missing here, so the
      // same country read two different ways on two screens — and the dial is how an
      // operator recognises a country in a buyer's chat, where the flag is often absent.
      width: "176px",
      sortable: true,
      value: (row) => (row.country_iso ?? "").toUpperCase(),
      render: (row) => (
        <CountryCell iso={row.country_iso} name={row.country_name} dial={row.dial_code} />
      ),
    },
    {
      key: "seller",
      header: "Account",
      title:
        "Which of your own connected accounts sold this — the accounts on Connects. The picker above says it for the whole page; this says it per row, which is the only reading that works with All accounts chosen.",
      width: "124px",
      sortable: true,
      filter: "select",
      // Between the number and the buyer, so the row reads left to right as what was sold,
      // who sold it, who bought it.
      value: (row) => row.seller_label ?? "",
      render: (row) =>
        row.seller_label ? (
          // The masked number on the tooltip rather than under the name: two accounts can carry
          // the same label — ".." is what an unread Telegram profile gives you — and the number
          // is the only thing that always tells them apart.
          <Tooltip tip={row.seller_phone_masked ?? undefined}>
            <span className="text-muted">
              {row.seller_label}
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
      key: "buyer",
      header: "Buyer",
      width: "116px",
      sortable: true,
      // The buyer's own name, not its key. The chart two panels up already says
      // "TG-LioN | API" while this column said `tglion`, and the CSV export below has always
      // done this lookup — the table was the only place still showing the database's word.
      // `row.buyer` stays the key underneath, because that is the identity everything else
      // matches on.
      value: (row) => buyerName(row.buyer),
      render: (row) => <span className="text-muted">{buyerName(row.buyer)}</span>,
    },
    {
      key: "quoted",
      header: "Quoted",
      width: "82px",
      align: "right",
      sortable: true,
      value: (row) => row.quoted_price_cents ?? 0,
      render: (row) =>
        row.quoted_price_cents !== null ? (
          <span className="font-mono tabular-nums text-muted">{money(row.quoted_price_cents)}</span>
        ) : (
          <span className="text-faint">—</span>
        ),
      total: (shown) =>
        money(shown.reduce((sum, row) => sum + (row.quoted_price_cents ?? 0), 0)),
      // No `hideBelow`. See *Buyer said* below: on this table a narrow window scrolls, it
      // does not drop columns.
    },
    {
      key: "paid",
      header: "Paid",
      width: "82px",
      align: "right",
      sortable: true,
      // Sorted, summed and shown on the *net* — an adjustment is what the sale earned, and
      // a corrected row that keeps displaying the buyer's first figure makes this column
      // stop adding up to the total the summary shows above it.
      value: (row) => row.net_cents,
      render: (row) =>
        // "Nothing was said" is not "nothing was paid". BOT - STAR confirms a sale without
        // ever naming a figure — its offer lives on an inline button, which is not message
        // text and so is not in the record. Printing $0.00 there claims the sale earned
        // nothing, which is false and is also what would drag the average down.
        unpriced(row) ? (
          <NotStated />
        ) : (
        <span
          className={cx(
            "font-medium font-mono tabular-nums",
            underQuote(saleLikeOf(row)) ? "text-warn" : "text-ink",
          )}
        >
          {row.adjustment_cents ? (
            <Tooltip tip={`recorded at ${money(row.price_cents)}, corrected by ${money(row.adjustment_cents)}`}>
              <span>
                {money(row.net_cents)}
                <span className="ml-1 text-2xs font-normal text-muted">adj</span>
              </span>
            </Tooltip>
          ) : (
            row.price_display
          )}
        </span>
        ),
      total: (shown) => money(shown.reduce((sum, row) => sum + row.net_cents, 0)),
    },
    {
      key: "verification",
      header: "Verified",
      width: "96px",
      // Three states, because the fact has three. It read as two for as long as nothing
      // wrote `rejected_at` — so a sale the buyer had refused outright ("Number verification
      // expired .. Nothing was added to your balance") sat here saying *pending* for ever,
      // was counted as unverified by `reporting`, and was chased daily by `notifications`
      // for money that could never arrive. Both of those already excluded rejected sales;
      // the exclusion simply could not fire.
      // Four states, not three: a blocked sale read *pending* here and *blocked · another
      // device* two cells to the right, and *blocked* on the Sold view (D66, §171).
      value: (row) => verifiedWord(saleLikeOf(row)),
      render: (row) => <VerifiedPill sale={saleLikeOf(row)} />,
    },
    {
      key: "window",
      header: "Window",
      title:
        "How long the buyer said it would take, and how much of it has gone. Money inside the window is not yours yet; a sale still waiting after it has run out is the one to chase. A verified or refused sale shows when it ended.",
      // 124px: `overdue 6h 48m` is the longest thing this cell says, and the bar under it wants
      // the full width to be readable as a proportion.
      width: "124px",
      // Sorts by how much time is left — overdue first, then the most urgent. `verified`
      // sorts last because it no longer has a deadline worth watching.
      value: (row) => windowSort(saleLikeOf(row)),
      render: (row) => <Window sale={saleLikeOf(row)} />,
    },
    {
      key: "source",
      // **What the buyer said**, not only how the sale reached us.
      //
      // It printed the provenance alone — *run · by hand · buyer's chat*, in the operator's
      // words (D66, §171) — and on a reconciled page that is the same answer on every row. The
      // sentence behind the row was in the database the whole time (`raw_price_line`, on all
      // 972 sales here) and reached the CSV export and nothing else. The buyer's own word
      // leads now, with the provenance under it and the whole sentence on the hover.
      header: "Buyer said",
      title:
        "The buyer's own words about this number — its confirmation, or its refusal once there is one — and how the sale reached the books.",
      width: "128px",
      sortable: true,
      // Sorted and filtered on the word, not the sentence: `Congrats` and
      // `Congratulations, the number … has been verified` are one answer said twice.
      value: (row) => saidWord(row.said) || sourceWord(row.source),
      render: (row) => <SaidCell said={row.said} source={row.source} />,
      // **This table scrolls rather than drops.** `hideBelow: "xl"` meant that at the width
      // the operator actually works at — 1369px, below Tailwind's `xl` — the buyer's own word
      // about the sale was simply not on the page, with nothing to say so. The *View* control
      // is how a column is put away; a media query is not, because nobody chose it and
      // nothing reports it. The table has scrolled sideways since it had a `minWidth`, and
      // the pinned Actions column keeps its shadow while there is more to reach, so the cost
      // of keeping every column is a drag and the cost of dropping one was a wrong answer.
      // Asked and settled with the operator, 2026-09-10.
    },
  ];

  return (
    <Page>
      {reconciling && <ReconcileModal onClose={() => setReconciling(false)} />}
      <PageHeader
        title="Sales"
        /* One control, and it is the glyph (§218).
           *Export CSV* came off on the operator's instruction — `GET /sales/export.csv` is
           untouched and still answers, so this is the button and not the feature.
           *Reconcile* keeps its dialog and loses its word and its old mark: `Refresh` is the
           circular arrow this app already spends on *reload this panel*, and reconciling is
           not a reload — it is reading a buyer's chat and ticking the books against it, which
           is what `ListChecks` draws. */
        actions={
          <IconButton
            label="Reconcile against a buyer — read their chat and make the books agree"
            onClick={() => setReconciling(true)}
          >
            <Icon.ListChecks size={15} {...ICON} />
          </IconButton>
        }
        tools={
          <>
            {/* Whose sales, on the left: it decides what the rest of the row is about.
                Follows the connected account until the operator chooses here. Every account
                the app holds is offered by name — a signed-out one included, because its
                sales are on the books — and *All Accounts* is everything, the sales traceable
                to no account among them. Names only, at the operator's request (§169): the
                counts, the connected/signed-out word and the *default* mark came off the
                options, and the "N sold by this app · N read from a buyer's chat · N recorded
                by hand" line that stood beside the picker is gone with them. */}
            {(byAccount.length > 0 || accounts.length > 0) && (
              /* The name, on the operator's instruction (§218) — `Md. Rakib`, not
                 `Md. Rakib · 88016…81 · 17`.
                 The number and the count were added because a label comes from the account's
                 own Telegram profile, which its owner is free to set to anything: one on these
                 books renders as two dots, and a picker that says nothing is worse than a
                 cluttered one. That reason survives without the clutter — `accountName` falls
                 back to the username and then to the masked number, so an account with no
                 usable label still names itself, and every account that *has* one now reads as
                 the one word it is. The count was never part of the name.
                 150px rather than 190 to match: the widest thing in it is *All Accounts*. */
              <span className="w-[150px] shrink-0">
                <Tooltip tip="A sale is counted for the account whose offer names it. A signed-out account keeps its rows and its history. All Accounts is every account this app holds; sales through accounts since deleted from the app are off this page.">
                  <select
                    className={selectClass}
                    aria-label="Show sales through"
                    value={account}
                    onChange={(event) => setPickedAccount(event.target.value)}
                  >
                    {byAccount
                      .filter((row) => row.phone !== null)
                      .map((row) => (
                        <option key={row.phone ?? ""} value={row.phone ?? ""}>
                          {accountName({
                            label: row.label,
                            phone_masked: row.phone_masked ?? "",
                          })}
                        </option>
                      ))}
                    {quiet.map((row) => (
                      <option key={row.phone} value={row.phone}>
                        {accountName(row)}
                      </option>
                    ))}
                    <option value="">All Accounts</option>
                  </select>
                </Tooltip>
              </span>
            )}

            {/* Window on the right. `ml-auto` pushes it and everything after it to the far
                end of the row, so the toolbar reads left to right as *whose sales* then *over
                what period* — the narrowing choice first, the framing one last.

                The "N sales name this account · your default · Every account" line that used
                to sit here is gone at the operator's request. Nothing was lost with it: the
                select already carries the account's name and its `· default` mark, and it
                already offers *Every account*. What the note said that the control does not is
                in the select's `title` below. */}
            {/* The control alone. The word *Window* and the "8/27/2026 → today" beside it both
                said what the pressed segment already says, and the date was the more misleading
                of the two: every range here is a rolling one counted back from now, so a fixed
                start date read as a calendar boundary the page does not have. `ariaLabel` keeps
                the group named for a screen reader, which has no pressed segment to look at.
                Each segment carries the span it means, for a hover. */}
            {/* The slice beside the account, on the left; the window alone on the right
                (§169, the operator's layout): what these rows are, then over what period. */}
            <span className="shrink-0">
              <Segmented
                value={show}
                onChange={(value) => setShow(value as typeof show)}
                ariaLabel="Show which sales"
                options={[
                  { value: "all", label: "All", title: "Every sale in this window" },
                  {
                    value: "verified",
                    label: "Verified",
                    title: "Sales the buyer has confirmed",
                  },
                  {
                    value: "waiting",
                    label: "Waiting",
                    title: "Agreed, still inside the buyer's verification window",
                  },
                  {
                    value: "refused",
                    label: "Refused",
                    title: "Sales the buyer refused after the hand-over — void, not waiting",
                  },
                  /* *Not stated* was a fifth chip here and a fifth tile below, and both
                     came off on the operator's instruction (§218). The fact itself has not
                     gone anywhere: the *Paid* column still prints **not stated** on the rows
                     it belongs to, and `?status=unstated` still narrows to them — this is the
                     two summaries of it, not the thing. */
                ]}
              />
            </span>
            <span className="ml-auto shrink-0">
              <Segmented
                value={range}
                onChange={setRange}
                ariaLabel="Date range"
                options={RANGES.map((entry) => ({
                  value: entry.value,
                  label: entry.label,
                  title:
                    entry.value === "3650"
                      ? "Every sale on record"
                      : `The last ${entry.value} ${entry.value === "1" ? "day" : "days"}, counted back from now`,
                }))}
              />
            </span>
          </>
        }
      />

      {/* Natural flow, so the page scrolls instead of cramming the stats,
          the charts and the table into one viewport. */}
      <PageFill flush className="scroll-area flex-1">
        <div className="border-b border-border/70 bg-surface/40 p-2 sm:p-2.5 md:p-3 shrink-0">
          <Grid cols={4}>
            <Stat
              label="Sales"
              value={unread ? "—" : (s?.count ?? 0)}
              icon={<Icon.Sales size={13} {...ICON} />}
              loading={summary.isLoading}
              onClick={() => openSlice("all")}
              active={show === "all"}
              hint="Every sale in this window — show them all below"
              delta={
                before && s
                  ? change(
                      s.count,
                      before.count,
                      String,
                      `${s.count} sales against ${before.count} in ${period}`,
                    )
                  : null
              }
              sub={
                s
                  ? `${money(agreedCents)} agreed${
                      s.unpriced_count ? ` · ${s.unpriced_count} name no amount` : ""
                    }`
                  : unread
                    ? "the figures could not be read — the panel below says why"
                    : undefined
              }
              chart={
                s && s.count > 0 ? (
                  <Composition
                    parts={[
                      { key: "verified", label: "verified", count: s.verified_count, tone: "good" },
                      { key: "waiting", label: "waiting", count: s.pending_count, tone: "warn" },
                      ...(blockedOnly > 0
                        ? [{ key: "blocked", label: "blocked", count: blockedOnly, tone: "neutral" as const }]
                        : []),
                      { key: "refused", label: "refused", count: s.rejected_count, tone: "bad" },
                    ]}
                  />
                ) : undefined
              }
            />
            {/* Received, and not-yet-received, as two figures rather than one — `net` answered
                *what was agreed* and was read as *what came in*. Adjustments ride with the
                verified figure because a correction is only ever made against money counted. */}
            <Stat
              label="Verified"
              value={unread ? "—" : money(verifiedCents)}
              tone="good"
              icon={<Icon.Money size={13} {...ICON} />}
              loading={summary.isLoading}
              onClick={() => openSlice("verified")}
              active={show === "verified"}
              hint="The sales the buyer has confirmed — show only those below"
              delta={
                before
                  ? change(
                      verifiedCents,
                      before.verified_cents + before.adjustments_cents,
                      money,
                      `${money(verifiedCents)} confirmed against ${money(
                        before.verified_cents + before.adjustments_cents,
                      )} in ${period}`,
                    )
                  : null
              }
              sub={
                s
                  ? [
                      `${s.verified_count} of ${s.count} confirmed · ${confirmedShare}%`,
                      s.adjustments_cents !== 0 ? `adjusted ${money(s.adjustments_cents)}` : null,
                    ]
                      .filter(Boolean)
                      .join(" · ")
                  : undefined
              }
              chart={
                s && s.count > 0 ? (
                  <div className="space-y-1">
                    <Progress value={s.verified_count} max={s.count} tone="good" />
                    {average !== null && (
                      <p className="text-xs text-muted">
                        <span className="font-mono tabular-nums text-ink">{money(average)}</span> a
                        sale, on average
                      </p>
                    )}
                  </div>
                ) : undefined
              }
            />
            {/* Money still coming, and **when**. `pending_count` is every unsettled sale,
                overdue ones included, so the late ones are said apart and not counted twice.
                Blocked is its own bucket: waiting on a sign-out, not on the clock. */}
            <Stat
              label="Waiting"
              value={unread ? "—" : money(s?.pending_cents ?? 0)}
              tone={overdue > 0 ? "warn" : undefined}
              icon={<Icon.Clock size={13} {...ICON} />}
              loading={summary.isLoading}
              onClick={() => openSlice("waiting")}
              active={show === "waiting"}
              hint="Agreed, and still inside the buyer's window — show only those below"
              sub={
                s
                  ? s.pending_count === 0 && s.blocked_count === 0
                    ? "nothing waiting — every sale here has its answer"
                    : [
                        pending > 0 ? `${pending} inside the window` : null,
                        overdue > 0 ? `${overdue} overdue — worth a reconcile` : null,
                        s.blocked_count > 0
                          ? `${s.blocked_count} blocked (${money(s.blocked_cents)})`
                          : null,
                      ]
                        .filter(Boolean)
                        .join(" · ")
                  : undefined
              }
              chart={
                pending > 0 && waitingRows.data ? (
                  <NextDue rows={waitingRows.data.items} buyerName={buyerName} inside={pending} />
                ) : undefined
              }
            />
            {/* A refusal is money that will not come. Its own bucket: not waiting (it is over),
                not verified (nothing landed). A zero is said as the good news it is, in a word;
                anything else says how much, how many, what share — and why, in the buyers' own
                words. */}
            <Stat
              label="Refused"
              value={!s ? "—" : s.rejected_count > 0 ? money(s.rejected_cents) : "None"}
              tone={!s ? "neutral" : s.rejected_count > 0 ? "bad" : "good"}
              icon={<Icon.Alert size={13} {...ICON} />}
              loading={summary.isLoading}
              onClick={() => openSlice("refused")}
              active={show === "refused"}
              hint="Sales the buyer refused after the hand-over — show only those below"
              sub={
                !s
                  ? undefined
                  : s.rejected_count > 0
                    ? `${s.rejected_count} sale${s.rejected_count === 1 ? "" : "s"} handed back · ${refusedShare}% of ${s.count}`
                    : "no buyer refused a sale in this window"
              }
              chart={
                (s?.rejected_count ?? 0) > 0 && refusedRows.data ? (
                  <Reasons rows={refusedRows.data.items} of={s?.rejected_count} />
                ) : undefined
              }
            />
          </Grid>
        </div>

        <div className="flex-1 p-2.5 sm:p-3 md:p-3.5 space-y-3">
          <div className="grid grid-cols-1 gap-2.5 sm:gap-3 lg:grid-cols-[1.6fr_1fr] 2xl:grid-cols-[1.8fr_1fr]">
            <Panel
              title="Revenue by day"
              icon={<Icon.Sales size={13} {...ICON} />}
              loading={summary.isLoading}
              busy={summary.isFetching}
              error={summary.error}
              onRetry={() => summary.refetch()}
              skeleton={<SkeletonChart height={100} />}
              className="min-h-[220px] lg:h-[244px]"
              fill
              bodyClassName="p-3"
            >
              <AreaLine data={daily} height={178} format={(cents) => money(cents)} />
            </Panel>

            <Panel
              title="By buyer, and by country"
              icon={<Icon.Globe size={13} {...ICON} />}
              loading={summary.isLoading}
              error={summary.error}
              onRetry={() => summary.refetch()}
              bodyClassName="scroll-area p-3"
              /* Tall enough for what it draws.
                 164px was the height of the revenue chart beside it, and this panel holds up
                 to four buyers, a rule and six countries — about 243. So on the operator's own
                 books it clipped: a scrollbar down the side and the country half cut through
                 the middle of a row, which reads as a rendering fault rather than as a list
                 that continues. Both panels are one band now, and the chart took the extra
                 height rather than leaving it empty. */
              className="min-h-[220px] lg:h-[244px]"
              fill
            >
              {(summary.data?.per_buyer.length ?? 0) === 0 ? (
                <EmptyState title="Nothing sold in this range" compact />
              ) : (
                <div className="space-y-2.5">
                  <HBars
                    // A buyer whose every sale came without a figure must not read `$0.00`
                    // beside two that state theirs. BOT - STAR's 140 confirmations are real
                    // sales; what is missing is the amount, and "not stated" is the only
                    // honest thing to print. Partly-unpriced buyers show what is known and
                    // say how much is not.
                    data={(summary.data?.per_buyer ?? []).map((row) => ({
                      label:
                        buyers.data?.find((b) => b.key === row.buyer)?.display_name ?? row.buyer,
                      value: row.gross_cents,
                      display: row.unpriced === row.sales ? "not stated" : undefined,
                      hint:
                        row.unpriced === row.sales
                          ? `${row.sales} sale(s) · this buyer never states an amount, so no money is recorded — it is unknown, not zero`
                          : row.unpriced
                            ? `${row.sales} sale(s) · ${money(row.gross_cents)} · ${row.unpriced} stated no amount`
                            : `${row.sales} sale(s) · ${money(row.gross_cents)}`,
                    }))}
                    format={(cents) => money(cents)}
                    labelWidth={RANK_LABEL_WIDTH}
                  />
                  <div className="border-t border-line pt-2">
                    <HBars
                      // The summary sends the literal "??" for a sale with no country, and
                      // this drew it as the label *and* as a flag — a row reading "?? ??".
                      // Every sale reconstructed from a buyer's credit message has no
                      // country (the account was never in this machine's inventory), so on
                      // a fresh install that is the only row there is. `CountryCell` has
                      // always called this "Unknown"; the chart now says the same word.
                      data={(summary.data?.per_country ?? []).slice(0, 6).map((row) => {
                        const known = row.country !== "??";
                        return {
                          label: known ? row.country.toUpperCase() : "Unknown",
                          value: row.gross_cents,
                          hint: `${row.sales} sale(s) · ${money(row.gross_cents)}${
                            known ? "" : " · no country on the sale — reconstructed from the buyer's own message"
                          }`,
                        };
                      })}
                      format={(cents) => money(cents)}
                      leading={(point) => (
                        <Flag iso={point.label === "Unknown" ? null : point.label} />
                      )}
                      labelWidth={RANK_LABEL_WIDTH}
                    />
                  </div>
                </div>
              )}
            </Panel>
          </div>

          {/* *What a country is worth* stood here from D58 to §169. It is on the Prices page
              now, at the operator's request, beside the pulse strip that shows every move. */}

          {/* A fixed height, ~15 dense rows tall (`DataTable` is `h-full` and scrolls its own
              body, so it needs a bounded parent). In the old fill layout the table took only the
              viewport's leftover — five or six rows on a laptop; now it always shows a proper page
              of sales and scrolls internally for more, while the page itself scrolls to reach it.
              No panel header or footer note: the table names itself in its own toolbar. */}
          <Panel bodyClassName="p-0" className="h-[620px] shrink-0">
            <DataTable
              id="sales"
              rows={rows}
              columns={columns}
              getKey={(row) => row.id}
              totals
              searchPlaceholder="Number, buyer or country"
              // Names the slice when one is pressed. The tiles above always describe the whole
              // window, so a table showing 25 rows under a tile reading 734 has to say which
              // of the two is narrower and why — otherwise it reads as the ledger losing rows.
              title={`${rows.length}${totalRows > rows.length ? ` of ${totalRows}` : ""} sale${
                totalRows === 1 ? "" : "s"
              }${show === "all" ? "" : ` · ${show === "unstated" ? "not stated" : show}`}`}
              loading={sales.isLoading}
              error={sales.error}
              onRetry={() => sales.refetch()}
              rowTone={(row) =>
                (row.blocked_at && !row.verified_at) || underQuote(saleLikeOf(row)) ? "warn" : undefined
              }
              // The table pins these right and gives them a header. As a column with
              // `pin: "right"` they landed between Verified and Source with a blank
              // heading — that option is declared on Column and does nothing.
              // One column, one question: is this money confirmed?
              //
              // **The icon is the state, in the state's colour**, matching the *Verified* pill
              // three cells to the left exactly: a green tick verified, an amber clock pending,
              // a red cross refused. It used to draw the *opposite* action instead — an amber
              // clock on a verified row, a green tick on a pending one — which reads as the
              // status being the other thing, on the one column whose colour the eye uses to
              // scan for what still owes money. Clicking still toggles, and the title says so.
              //
              // **Three states, three answers.** This branched on `verified_at` alone, which is
              // §101's bug in the action rather than in the column it fixed: a *refused* sale
              // has no `verified_at`, so it fell into the else and offered a green tick reading
              // "Mark verified — you have seen the buyer credit this" beside a number TG-Lion
              // had said `❄️ Freeze … No Add` about. Unreachable until §135 made reconciliation
              // read refusals at all, and live on two rows the moment it did.
              //
              // A refusal gets no button. `rejected_at` is the buyer's own word, and
              // `/sales/{id}/unverify` deliberately refuses to touch it — "nothing here should
              // be able to write it by looking like an undo". There is no endpoint to un-refuse
              // a sale because there should not be one: recovering a refused number means
              // offering it again (**[Q16]**, TG-Lion's seven-day window), not editing the
              // ledger to say it was paid.
              actionsWidth="76px"
              actions={(row) => {
                const busy =
                  (unverify.isPending && unverify.variables === row.id) ||
                  (verify.isPending && verify.variables === row.id);
                // A refusal is the buyer's own word: an icon, in the same red the pill uses,
                // and not a button. There is nothing to click because there is no endpoint to
                // un-refuse a sale, deliberately (see above).
                if (row.rejected_at && !row.verified_at) {
                  return (
                    <Tooltip
                      tip="The buyer refused this one in its own words, and that is not something this screen may overturn. Recovering the number means offering it again, not marking the sale paid."
                      focusable
                    >
                      <span
                        role="img"
                        aria-label="Refused by the buyer"
                        className="flex h-[26px] items-center justify-center text-bad"
                      >
                        <Icon.Fail size={14} {...ICON} />
                      </span>
                    </Tooltip>
                  );
                }
                return row.verified_at ? (
                  <IconButton
                    size="sm"
                    label="Verified — the buyer's credit is on record. Click to put it back to waiting; that does not mean the buyer refused."
                    disabled={busy}
                    onClick={() => unverify.mutate(row.id)}
                    tone="good"
                  >
                    {busy ? (
                      <Icon.Spinner size={14} {...ICON} className="animate-spin" />
                    ) : (
                      <Icon.Verify size={14} {...ICON} />
                    )}
                  </IconButton>
                ) : (
                  <IconButton
                    size="sm"
                    label="Not confirmed yet. Click to mark verified — you have seen the buyer credit this. Reconciliation sets it too, from the buyer's own message."
                    disabled={busy}
                    onClick={() => verify.mutate(row.id)}
                    tone="warn"
                  >
                    {busy ? (
                      <Icon.Spinner size={14} {...ICON} className="animate-spin" />
                    ) : (
                      <Icon.Pending size={14} {...ICON} />
                    )}
                  </IconButton>
                );
              }}
              dense
              empty={
                <EmptyState
                  title="No sales in this range"
                  hint="Widen the date range, or sell something."
                  icon={<Icon.Sales size={16} {...ICON} />}
                />
              }
            />
            {sales.hasNextPage && (
              <div className="flex items-center justify-center gap-3 border-t border-line px-3 py-2.5 text-sm text-muted">
                <span>
                  Showing {rows.length} of {totalRows}; the figures above count all of them.
                </span>
                <Button
                  size="sm"
                  variant="default"
                  loading={sales.isFetchingNextPage}
                  onClick={() => sales.fetchNextPage()}
                >
                  Show {Math.min(200, totalRows - rows.length)} more
                </Button>
              </div>
            )}
          </Panel>
        </div>
      </PageFill>
    </Page>
  );
}

/**
 * Paste a buyer's own messages in and make the books agree with them.
 *
 * `POST /buyers/{key}/reconcile` and `…:preview` have existed since P1 and **nothing in the
 * UI called either** — so every runbook step that says "run a reconcile" was CLI-only:
 * finalising a wait-time sale when `Congrats +<phone> Add $X` finally lands, mirroring
 * `/settings` into `buyer_balances`, catching accounts a buyer paid for that we have no
 * record of holding.
 *
 * Preview first, always. It runs the real ingest inside a savepoint and rolls it back, so
 * what it shows is exactly what committing will do — not a second implementation that can
 * drift out of step with the first.
 */
function ReconcileModal({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const buyers = useQuery({ queryKey: ["buyers", true], queryFn: () => api.buyers(true) });
  const [buyer, setBuyer] = useState("");
  const [text, setText] = useState("");

  useEffect(() => {
    if (!buyer && buyers.data?.length) setBuyer(buyers.data[0].key);
  }, [buyer, buyers.data]);

  /** One message per block, separated by a blank line — the shape the CLI already takes. */
  const messages = useMemo(
    () =>
      text
        .split(/\n\s*\n/)
        .map((block) => block.trim())
        .filter(Boolean),
    [text],
  );

  const preview = useMutation({
    mutationFn: () => api.reconcilePreview(buyer, messages),
    onError: (error) => toast.error("Could not read those", problemOf(error)?.detail),
  });

  const commit = useMutation({
    mutationFn: () => api.reconcile(buyer, messages),
    onSuccess: () => {
      ["sales", "sales-summary", "buyers", "accounts", "notifications", "dashboard"].forEach(
        (key) => queryClient.invalidateQueries({ queryKey: [key] }),
      );
      toast.success("Reconcile queued", "The books will agree with the buyer in a moment.");
      onClose();
    },
    onError: (error) => toast.error("Could not reconcile", problemOf(error)?.detail),
  });

  const found = preview.data;
  const nothingToApply =
    !found || (found.sales_recorded === 0 && found.sales_verified.length === 0);

  return (
    <Modal
      width="lg"
      title="Reconcile against a buyer"
      subtitle="Paste what the bot said — one message per block, a blank line between. Nothing is sent to Telegram."
      icon={<Icon.Refresh size={16} {...ICON} />}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            loading={commit.isPending}
            disabled={nothingToApply}
            onClick={() => commit.mutate()}
          >
            Apply to the books
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <div className="w-[220px]">
          <Field label="Buyer">
            <select
              className={selectClass}
              value={buyer}
              onChange={(event) => {
                setBuyer(event.target.value);
                preview.reset();
              }}
            >
              {(buyers.data ?? []).map((entry) => (
                <option key={entry.key} value={entry.key}>
                  {entry.display_name}
                </option>
              ))}
            </select>
          </Field>
        </div>

        <Field
          label="Their messages"
          hint="Congrats … Add 1$ · Account Received … · Freeze … No Add · the /settings balance panel"
        >
          <textarea
            className={cx(textareaClass, "min-h-[150px] font-mono text-sm")}
            value={text}
            placeholder={"Congrats +34600333214 Add 1$\n\nFreeze +34643850914 No Add"}
            onChange={(event) => {
              setText(event.target.value);
              preview.reset();
            }}
          />
        </Field>

        <div className="flex items-center gap-2">
          <Button
            loading={preview.isPending}
            disabled={!buyer || messages.length === 0}
            onClick={() => preview.mutate()}
          >
            Read {messages.length || ""} message{messages.length === 1 ? "" : "s"}
          </Button>
          <span className="text-sm text-muted">Nothing is written until you apply it.</span>
        </div>

        {found && (
          <div className="rounded-[7px] border border-line bg-sunken p-3 text-sm leading-relaxed">
            <p className="text-ink">
              <strong>{found.events_parsed}</strong> of {found.messages_read} understood ·{" "}
              <strong>{found.sales_recorded}</strong> new sale
              {found.sales_recorded === 1 ? "" : "s"} ({money(found.revenue_cents)}) ·{" "}
              <strong>{found.sales_verified.length}</strong> confirmed
            </p>
            {found.accounts_marked_sold.length > 0 && (
              <p className="mt-1 text-muted">
                Would mark sold: {found.accounts_marked_sold.join(", ")}
              </p>
            )}
            {found.unknown_to_us.length > 0 && (
              <p className="mt-1 text-warn">
                They paid for numbers we have no record of holding: {found.unknown_to_us.join(", ")}
              </p>
            )}
            {found.unreadable.length > 0 && (
              <p className="mt-1 text-faint">
                {found.unreadable.length} block(s) said nothing about an account.
              </p>
            )}
            {nothingToApply && (
              <p className="mt-1 text-faint">
                Nothing here changes the books — the sales are already recorded, or no message
                named an account.
              </p>
            )}
          </div>
        )}
      </div>
    </Modal>
  );
}
