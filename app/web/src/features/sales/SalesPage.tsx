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
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type SaleRow } from "../../api/client";
import { STATE_WORD, accountName, effectiveDefault } from "../profile/accounts";
import { useToast } from "../../components/toast";
import { AreaLine, HBars } from "../../components/charts";
import { PricePanel } from "./PricePanel";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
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
  Pill,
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

/** A sale whose buyer confirmed it without naming an amount.
 *
 *  BOT - STAR's credit is "🎉 Congratulations, number +… confirmed" and nothing else — the
 *  offer was on an inline button, which never reaches the message record. `price_cents` is 0
 *  because there is no figure to put there, not because the sale was worth nothing, and the
 *  two must not read the same on a page about money. */
const unpriced = (row: SaleRow) => row.price_source === "unstated";

export function SalesPage() {
  useTicker(60_000);

  /* 3d, not 30d. A run is checked the morning after it happened: TG-Lion credits eighteen
     hours after the receipt, so three days covers last night and the two before it while
     keeping the table short enough to read every row. A month opens on 82 rows of mostly
     settled history, which is a report rather than a working view. */
  /* Opens on **All**, not three days.
   *
   * Three days is the right window for "did last night get paid", and it was chosen for that.
   * But it is the wrong default for the page that is meant to be the record: on this machine
   * three days is 79 of 734 sales and $52.30 of $430.14, and nothing on the screen said the
   * other 655 existed — a range control set to a narrow default reads as an empty ledger, not
   * as a filtered one. The narrow windows are one click away and now say what they cost. */
  const [range, setRange] = useState<string>("3650");
  /* Which slice of the window the table shows.
   *
   * Not a Filters panel — that came off this page at the operator's request and stays off.
   * This is one control for the split the tiles above it now draw: each tile names a
   * population, and a number you cannot open is a number you have to take on trust. It
   * filters the rows already loaded, so it is instant and cannot disagree with the tiles —
   * both describe the same window, and only the tiles ever describe money. */
  const [show, setShow] = useState<"all" | "verified" | "pending" | "refused" | "unstated">("all");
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
  const seller = account || undefined;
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
      toast.success("Back to pending", "The verification was cleared. The sale itself is unchanged.");
    },
    onError: (error) => toast.error("Could not mark that", problemOf(error)?.detail),
  });
  const days = Number(range);
  const from = useMemo(() => new Date(Date.now() - days * DAY_MS).toISOString(), [days]);

  // Every page, not the first one.
  //
  // This used to fetch a single page at the server's 200-row cap and ignore `total`, with
  // no pagination — so past 200 sales in the window the "Paid under quote" tile, the delta
  // totals, the pending count and the revenue chart were all computed from a slice, with
  // nothing on screen to say so. That is the wrong failure for the page whose stated job is
  // "the only place a buyer quietly paying less than it promised becomes visible".
  const sales = useQuery({
    queryKey: ["sales", days, account],
    queryFn: async () => {
      const first = await api.sales({ from_: from, page_size: 200, seller });
      const items = [...first.items];
      for (let page = 2; items.length < first.total; page += 1) {
        const next = await api.sales({ from_: from, page_size: 200, page, seller });
        if (!next.items.length) break;
        items.push(...next.items);
      }
      return { ...first, items };
    },
  });
  const summary = useQuery({
    queryKey: ["sales-summary", days, account],
    queryFn: () => api.salesSummary({ from_: from, seller }),
  });
  /* Every choice the picker offers, with its count — computed by the server over the whole
     window regardless of the scope, so the numbers on the options do not move when one is
     chosen. Accounts with nothing in the window are still offered, at zero. */
  const byAccount = summary.data?.by_account ?? [];
  const unattributed = byAccount.find((row) => row.phone === null)?.count ?? 0;
  const everyCount = byAccount.reduce((sum, row) => sum + row.count, 0);
  const quiet = accounts.filter((row) => !byAccount.some((entry) => entry.phone === row.phone));
  /* What the window is actually made of, in the words the operator asked the question in:
     "is this still showing the previous account's data?". `elsewhere_count` answers a
     different question — how many name no account held here — and lumps a sale reconstructed
     from a deleted account's chat together with one the operator typed in. `source` is a
     typed column and separates them without inferring anything. */
  const composition = useMemo(() => {
    const by = summary.data?.by_source ?? {};
    const parts: string[] = [];
    if (by.app) parts.push(`${by.app} sold by this app`);
    if (by.buyer_history) parts.push(`${by.buyer_history} read from a buyer's chat`);
    if (by.manual) parts.push(`${by.manual} recorded by hand`);
    for (const [key, count] of Object.entries(by)) {
      if (!["app", "buyer_history", "manual"].includes(key)) parts.push(`${count} ${key}`);
    }
    return parts.join(" · ");
  }, [summary.data?.by_source]);
  const buyers = useQuery({ queryKey: ["buyers"], queryFn: () => api.buyers() });

  /** A buyer's own name for its key, falling back to the key while the list is loading or
   *  when a sale names a buyer that has since been removed. */
  const buyerName = useCallback(
    (key: string) => buyers.data?.find((b) => b.key === key)?.display_name ?? key,
    [buyers.data],
  );

  const all = sales.data?.items ?? [];
  const rows = useMemo(() => {
    if (show === "verified") return all.filter((sale) => sale.verified_at);
    if (show === "pending")
      return all.filter((sale) => !sale.verified_at && !sale.rejected_at && !sale.blocked_at);
    if (show === "refused") return all.filter((sale) => sale.rejected_at);
    if (show === "unstated") return all.filter(unpriced);
    return all;
  }, [all, show]);

  const daily = useMemo(() => {
    // One bucket per day, capped so the axis stays readable — stated rather than silently
    // drawing a month of a ninety-day range.
    //
    // Never fewer than two. The buckets are *calendar* days and the window is a *rolling* one,
    // so 24h reaches back into yesterday: with a single bucket a sale from twenty hours ago is
    // counted in every total on the page and drawn nowhere, which is the chart disagreeing
    // with the tile beside it.
    const buckets = Math.min(Math.max(days, 2), 30);
    const totals = new Map<string, number>();
    for (const sale of all) {
      const key = sale.sold_at.slice(0, 10);
      totals.set(key, (totals.get(key) ?? 0) + sale.net_cents);
    }
    const points = [];
    for (let index = buckets - 1; index >= 0; index--) {
      const date = new Date(Date.now() - index * DAY_MS);
      const key = date.toISOString().slice(0, 10);
      points.push({
        label: `${date.getDate()}`,
        value: totals.get(key) ?? 0,
        hint: date.toLocaleDateString(undefined, { day: "numeric", month: "short" }),
      });
    }
    return points;
  }, [all, days]);

  // `unpriced` still marks the rows in the table (the *paid* column prints "not stated"
  // rather than $0.00); the counting moved to the summary, which does it over the whole
  // window instead of the rows this page happens to have loaded.

  const shortfalls = useMemo(() => all.filter(delta), [all]);
  // No shortfall and no quote are different facts. Reporting "every sale paid what was
  // quoted" over a window where nothing carried a quote states a comparison that never
  // happened — and a buyer paying under its own advertised rate would look identical.
  const quotedCount = useMemo(
    () => all.filter((sale) => sale.quoted_price_cents != null).length,
    [all],
  );
  const shortfallCents = shortfalls.reduce(
    (sum, sale) => sum + ((sale.quoted_price_cents ?? 0) - sale.net_cents),
    0,
  );
  // Inside the window is not the same as overdue, and both were counted as "pending".
  // A sale past its deadline is the one that needs a person; a sale still inside it is
  // just money that has not landed yet.
  const nowMs = Date.now();
  // A refused sale is not unverified, it is finished. Counting it as pending kept it in the
  // "still inside the verification window" figure and then in *overdue*, which is the whole
  // reason `notifications` and `reporting` both try to exclude rejected sales — they simply
  // never could, because nothing wrote `rejected_at`.
  const unverified = all.filter((sale) => !sale.verified_at && !sale.rejected_at);
  // Blocked is its own bucket, kept out of pending/overdue: a sale the buyer will not verify
  // while our session is live is not waiting on the clock, it is waiting on our sign-out, and
  // counting it as "overdue" (which is what happened once its 1-hour window elapsed) points
  // the operator at the buyer instead of at the fix.
  const onTheClock = unverified.filter((sale) => !sale.blocked_at);
  const pending = onTheClock.filter(
    (sale) => !sale.verification_deadline_at || Date.parse(sale.verification_deadline_at) > nowMs,
  ).length;
  const overdue = onTheClock.length - pending;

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
      header: "Date & time",
      width: "168px",
      sortable: true,
      value: (row) => row.sold_at,
      // The same two-line cell the Imports history uses, for the same reasons. "16h ago" alone
      // is what the eye reads when scanning for the newest and useless for anything else: two
      // sales 20 hours apart both read "1d ago", and a row cannot be matched against the
      // buyer's own chat without a clock. Three facts, two lines, one column.
      render: (row) => (
        <span
          className="flex flex-col leading-tight"
          title={new Date(row.sold_at).toLocaleString()}
        >
          <span className="text-ink">{dayLabel(row.sold_at)}</span>
          <span className="text-[10.5px] text-faint">
            <span className="font-mono tabular-nums">{timeLabel(row.sold_at)}</span>
            {" · "}
            <RelativeTime value={row.sold_at} />
          </span>
        </span>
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
      hideBelow: "md",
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
          <span
            className="font-mono text-faint"
            title="This buyer confirmed the sale without stating an amount, so no price was recorded. It is not zero — it is unknown."
          >
            —
          </span>
        ) : (
        <span className={cx("font-medium font-mono tabular-nums", delta(row) ? "text-warn" : "text-ink")}>
          {row.adjustment_cents ? (
            <span title={`recorded at ${money(row.price_cents)}, corrected by ${money(row.adjustment_cents)}`}>
              {money(row.net_cents)}
              <span className="ml-1 text-[10px] font-normal text-muted">adj</span>
            </span>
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
      value: (row) =>
        row.verified_at ? "verified" : row.rejected_at ? "refused" : "pending",
      render: (row) =>
        row.verified_at ? (
          <Pill value="verified" kind="plain" tone="good" />
        ) : row.rejected_at ? (
          <span
            title={`The buyer refused this sale on ${new Date(row.rejected_at).toLocaleString()}. Nothing was credited and nothing will be — this is not waiting on anything.`}
          >
            <Pill value="refused" kind="plain" tone="bad" />
          </span>
        ) : (
          <Pill value="pending" kind="plain" tone="warn" />
        ),
    },
    {
      key: "window",
      header: "Window",
      title:
        "How long the buyer said it would take, and how much of it has gone. Money inside the window is not yours yet; a sale still pending after it has run out is the one to chase.",
      // 124px: `overdue 6h 48m` is the longest thing this cell says, and the bar under it wants
      // the full width to be readable as a proportion.
      width: "124px",
      // Sorts by how much time is left — overdue first, then the most urgent. `verified`
      // sorts last because it no longer has a deadline worth watching.
      value: (row) =>
        row.verified_at || !row.verification_deadline_at
          ? Number.MAX_SAFE_INTEGER
          : Date.parse(row.verification_deadline_at),
      render: (row) => <Window sale={row} nowMs={nowMs} />,
    },
    {
      key: "source",
      header: "Source",
      width: "80px",
      value: (row) => row.source,
      render: (row) => <span className="text-[11px] text-faint">{row.source}</span>,
      hideBelow: "xl",
    },
  ];

  return (
    <Page>
      {reconciling && <ReconcileModal onClose={() => setReconciling(false)} />}
      <PageHeader
        title="Sales"
        actions={
          <>
            <Button onClick={() => setReconciling(true)}>
              <Icon.Refresh size={12} {...ICON} />
              Reconcile
            </Button>
            <Button onClick={() => window.open(`/api/v1/sales/export.csv?from_=${from}`, "_blank")}>
              <Icon.Download size={12} {...ICON} />
              Export CSV
            </Button>
          </>
        }
        tools={
          <>
            {/* Whose sales, on the left: it decides what the rest of the row is about.
                Follows the connected account until the operator chooses here. Every account
                the app holds is offered — a signed-out one included, and said so, because its
                sales are on the books and this is where "then whose are the rest" is
                answered — and so are the sales traceable to no account at all. Each choice
                carries its count, so the question is answered before it is asked. */}
            {(byAccount.length > 0 || accounts.length > 0) && (
              <span className="w-[280px] shrink-0">
                <select
                  className={selectClass}
                  aria-label="Show sales through"
                  title="A sale is counted for the account whose offer names it. A signed-out account keeps its rows and its history. A sale reconstructed from a deleted account's chat, or recorded by hand with no observed seller, is traceable to no account and is offered as its own choice."
                  value={account}
                  onChange={(event) => setPickedAccount(event.target.value)}
                >
                  {byAccount
                    .filter((row) => row.phone !== null)
                    .map((row) => (
                      <option key={row.phone ?? ""} value={row.phone ?? ""}>
                        {row.label} · {row.authorized ? "connected" : "signed out"}
                        {row.authorized && row.is_default ? " · default" : ""} ({row.count})
                      </option>
                    ))}
                  {quiet.map((row) => (
                    <option key={row.phone} value={row.phone}>
                      {accountName(row)} · {STATE_WORD[row.state]} (0)
                    </option>
                  ))}
                  {unattributed > 0 && (
                    <option value="none">Not traceable to an account ({unattributed})</option>
                  )}
                  <option value="">Every account ({everyCount})</option>
                </select>
              </span>
            )}
            {/* Where the rows came from — `source` is a typed column that knows, and it is the
                only place the words "sold by this app" appear on the page now: a run or a hand
                sale the app itself made, as opposed to a sale read back out of a buyer's chat
                or typed in. Scoped to the account chosen, like every other figure here. */}
            {composition && (
              <span
                className="text-[11px] text-faint"
                title={
                  "Sold by this app: a run, or a hand sale made from this app. " +
                  "Read from a buyer's chat: reconciliation reconstructed it from ninety days of the buyer's own messages, which may have been read through an account since disconnected — it is on the books and stays there. " +
                  "Recorded by hand: the operator entered it; the app was never in that conversation."
                }
              >
                {composition}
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
            {/* The slice, then the window: what these rows are, then over what period. */}
            <span className="ml-auto shrink-0">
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
                    value: "pending",
                    label: "Pending",
                    title: "Agreed, still inside the verification window",
                  },
                  {
                    value: "refused",
                    label: "Refused",
                    title: "Sales the buyer refused after the hand-over — void, not pending",
                  },
                  {
                    value: "unstated",
                    label: "Not stated",
                    title: "Confirmed sales whose buyer never named an amount",
                  },
                ]}
              />
            </span>
            <span className="shrink-0">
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

      {/* Natural flow, so the page scrolls (like the dashboard) instead of cramming the stats,
          the charts and the table into one viewport. `PageFill` already scrolls on overflow; the
          previous `grid h-full … minmax(0,1fr)` fought it — everything was forced to fit, which
          left the table a handful of rows tall and nothing ever overflowed to scroll. */}
      <PageFill>
        <div className="flex flex-col gap-3">
          <Grid cols={6}>
            <Stat
              label="Sales"
              value={summary.data?.count ?? 0}
              icon={<Icon.Sales size={13} {...ICON} />}
              loading={summary.isLoading}
              // The count is every sale on the books in this window, priced or not — an
              // unpriced sale is a sold account. What is *money* is on the two tiles beside
              // it, so this one no longer repeats the pending count they own.
              sub={
                summary.data
                  ? `${summary.data.verified_count} confirmed${
                      summary.data.unpriced_count
                        ? ` · ${summary.data.unpriced_count} name no amount`
                        : ""
                    }`
                  : undefined
              }
            />
            {/* Received, and not-yet-received, as two figures rather than one.
                `net` was the sum of every sale in the window, which answers *what was agreed*
                and gets read as *what came in* — they differ by every sale still inside its
                verification window, which is money a buyer can still refuse. One tile cannot
                say both, so it stopped trying. Adjustments ride with the verified figure
                because a correction is only ever made against money already counted. */}
            <Stat
              label="Verified"
              value={money((summary.data?.verified_cents ?? 0) + (summary.data?.adjustments_cents ?? 0))}
              tone="good"
              icon={<Icon.Money size={13} {...ICON} />}
              loading={summary.isLoading}
              sub={
                summary.data
                  ? `${summary.data.verified_count} sale${summary.data.verified_count === 1 ? "" : "s"} the buyer confirmed${
                      summary.data.adjustments_cents !== 0
                        ? ` · adjustments ${money(summary.data.adjustments_cents)}`
                        : ""
                    }`
                  : undefined
              }
            />
            <Stat
              label="Pending"
              value={money(summary.data?.pending_cents ?? 0)}
              tone={overdue > 0 ? "warn" : undefined}
              icon={<Icon.Clock size={13} {...ICON} />}
              loading={summary.isLoading}
              sub={
                summary.data
                  ? [
                      `${summary.data.pending_count} still inside the window`,
                      overdue > 0 ? `${overdue} overdue` : null,
                      summary.data.blocked_count > 0
                        ? `${summary.data.blocked_count} blocked (${money(summary.data.blocked_cents)})`
                        : null,
                    ]
                      .filter(Boolean)
                      .join(" · ")
                  : undefined
              }
            />
            <Stat
              label="Paid under quote"
              value={money(shortfallCents)}
              tone={shortfallCents > 0 ? "warn" : "good"}
              icon={<Icon.Down size={13} {...ICON} />}
              loading={sales.isLoading}
              sub={
                shortfalls.length
                  ? `${shortfalls.length} sale${shortfalls.length === 1 ? "" : "s"} credited less than quoted`
                  : quotedCount === 0
                    ? "no sale in this window carried a quote to compare"
                    : `every sale paid what was quoted (${quotedCount} compared)`
              }
            />
            {/* A refusal is money that will not come, and until D62 nothing wrote it, so this
                tile would always have read zero. It is its own bucket: not pending (it is
                over), not verified (nothing landed), and it must not hide inside either. */}
            <Stat
              label="Refused"
              value={money(summary.data?.rejected_cents ?? 0)}
              tone={(summary.data?.rejected_count ?? 0) > 0 ? "bad" : undefined}
              icon={<Icon.Alert size={13} {...ICON} />}
              loading={summary.isLoading}
              sub={
                summary.data?.rejected_count
                  ? `${summary.data.rejected_count} sale${summary.data.rejected_count === 1 ? "" : "s"} the buyer handed back — void, not pending`
                  : "no sale in this window was refused"
              }
            />
            {/* *Average sale* stood here and is gone at the operator's request. It was one
                number over two populations — real money divided by a count that included every
                sale whose buyer never named a figure — and the honest version of it needed a
                footnote longer than the tile. What it was reaching for is on *Verified* and
                *Not stated*, each said plainly. */}
            <Stat
              label="Not stated"
              value={summary.data?.unpriced_count ?? 0}
              icon={<Icon.Alert size={13} {...ICON} />}
              loading={summary.isLoading}
              sub={
                summary.data?.unpriced_count
                  ? `sales with no amount — real, and not $0${
                      summary.data.unpriced_verified_count === summary.data.unpriced_count
                        ? " · all confirmed"
                        : ` · ${summary.data.unpriced_verified_count} confirmed`
                    }`
                  : "every sale in this window names its price"
              }
            />
          </Grid>

          <div className="grid grid-cols-1 gap-3 lg:grid-cols-[1.6fr_1fr]">
            <Panel
              title="Revenue by day"
              icon={<Icon.Sales size={13} {...ICON} />}
              rise={1}
              loading={sales.isLoading}
              busy={sales.isFetching}
              error={sales.error}
              onRetry={() => sales.refetch()}
              skeleton={<SkeletonChart height={100} />}
            >
              <AreaLine data={daily} height={102} format={(cents) => money(cents)} />
            </Panel>

            <Panel
              title="By buyer, and by country"
              icon={<Icon.Globe size={13} {...ICON} />}
              rise={2}
              loading={summary.isLoading}
              error={summary.error}
              onRetry={() => summary.refetch()}
              bodyClassName="scroll-area p-3"
              className="max-h-[164px]"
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
                    labelWidth={78}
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
                      labelWidth={62}
                    />
                  </div>
                </div>
              )}
            </Panel>
          </div>

          {/* The price up-and-down graph the operator asked for: what each buyer advertised
              for a country over time, and what this ledger was actually paid there, on one
              axis. Scoped to the same account and range as everything above it. */}
          <PricePanel countries={summary.data?.per_country ?? []} days={days} seller={seller} />

          {/* A fixed height, ~15 dense rows tall (`DataTable` is `h-full` and scrolls its own
              body, so it needs a bounded parent). In the old fill layout the table took only the
              viewport's leftover — five or six rows on a laptop; now it always shows a proper page
              of sales and scrolls internally for more, while the page itself scrolls to reach it.
              No panel header or footer note: the table names itself in its own toolbar. */}
          <Panel bodyClassName="p-0" rise={3} className="h-[620px] shrink-0">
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
              title={`${rows.length} sale${rows.length === 1 ? "" : "s"}${
                show === "all" ? "" : ` · ${show === "unstated" ? "not stated" : show}`
              }`}
              loading={sales.isLoading}
              error={sales.error}
              onRetry={() => sales.refetch()}
              rowTone={(row) => ((row.blocked_at && !row.verified_at) || delta(row) ? "warn" : undefined)}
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
                    <span
                      className="flex h-[26px] items-center justify-center text-bad"
                      title="The buyer refused this one in its own words, and that is not something this screen may overturn. Recovering the number means offering it again, not marking the sale paid."
                    >
                      <Icon.Fail size={14} {...ICON} />
                    </span>
                  );
                }
                return row.verified_at ? (
                  <IconButton
                    size="sm"
                    label="Verified — the buyer's credit is on record. Click to put it back to pending; that does not mean the buyer refused."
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
          </Panel>
        </div>
      </PageFill>
    </Page>
  );
}

/** What is left of the window the buyer named, counted down.
 *
 *  `UI-UX.md` has described this column as "Pending with countdown" for several revisions
 *  and the table only ever drew a static pill, so the one fact a pending sale is about —
 *  *how long until this is either money or gone* — was on no screen. TG-Lion says "Country
 *  wait time: 6 hrs" and then either credits the account or marks it deleted; a sale still
 *  pending after that is the one that needs a person.
 *
 *  Re-rendered by the page's 60s ticker, so it stays honest without its own timer. */
function Window({ sale, nowMs }: { sale: SaleRow; nowMs: number }) {
  if (sale.verified_at) return <span className="text-[11px] text-faint">—</span>;

  // A refusal ends the window. Counting down to a deadline for money the buyer has already
  // said is not coming is the same false promise the blocked case below was written to stop,
  // and it is worse: blocked can still pay once we sign out, refused never will.
  if (sale.rejected_at)
    return (
      <span
        className="text-[11px] text-faint"
        title={`Refused on ${new Date(sale.rejected_at).toLocaleString()}. There is no window left to wait out.`}
      >
        —
      </span>
    );

  // Blocked takes precedence over the clock. The buyer found a live session on the number
  // (TG GET's "active session … wait 24 hours") and restarted its clock. That session is not
  // this app's — the app signs out seconds after the receipt, and the record proves it — it is
  // another device's, the registrator's as a rule, which the buyer's own login can only end
  // once it is a day old (D57). This column used to say "sign out", and sent the operator
  // looking for a sign-out bug that was not there.
  if (sale.blocked_at) {
    const until = sale.verification_deadline_at
      ? ` It looks again at ${new Date(sale.verification_deadline_at).toLocaleString()}.`
      : " It looks again after 24 hours.";
    return (
      <span
        className="text-[11.5px] font-semibold text-bad"
        title={`The buyer found another device signed in to this number — not this app, which signed out at the receipt.${until}`}
      >
        blocked · another device
      </span>
    );
  }

  if (!sale.verification_deadline_at)
    return (
      <span className="text-[11px] text-faint" title="This buyer named no window.">
        no window
      </span>
    );

  const deadline = Date.parse(sale.verification_deadline_at);
  const left = deadline - nowMs;
  const stamp = new Date(sale.verification_deadline_at).toLocaleString();

  /* How much of the buyer's *own* window has gone. This is the fact the column could not say
     before: "overdue 7h" against TG-Lion's eighteen hours and against TG GET's one hour are
     different situations, and both printed the same six characters. The bar is measured from
     `sold_at`, so it is the buyer's promise on its own scale rather than a fixed one. */
  const opened = Date.parse(sale.sold_at);
  const total = deadline - opened;
  const elapsed = total > 0 ? Math.min(1, Math.max(0, (nowMs - opened) / total)) : 1;

  if (left <= 0)
    return (
      <span
        className="flex flex-col gap-[3px]"
        title={`The window closed at ${stamp} — ${duration(-left)} ago. Ask the buyer, or reconcile.`}
      >
        <span className="text-[11.5px] font-semibold leading-none text-bad">
          overdue {duration(-left)}
        </span>
        <Bar fraction={1} tone="bad" />
      </span>
    );

  const urgent = left < 3_600_000;
  return (
    <span className="flex flex-col gap-[3px]" title={`The buyer's window closes at ${stamp}.`}>
      <span
        className={cx(
          "font-mono text-[11.5px] leading-none tabular-nums",
          urgent ? "text-warn" : "text-muted",
        )}
      >
        {duration(left)} left
      </span>
      <Bar fraction={elapsed} tone={urgent ? "warn" : "neutral"} />
    </span>
  );
}

/** How far through the buyer's window this sale is. Three pixels; the number above it is the
 *  fact, this is the proportion. */
function Bar({ fraction, tone }: { fraction: number; tone: "neutral" | "warn" | "bad" }) {
  return (
    <span className="block h-[3px] w-full overflow-hidden rounded-full bg-sunken" aria-hidden>
      <span
        className={cx(
          "block h-full rounded-full",
          tone === "bad" ? "bg-bad" : tone === "warn" ? "bg-warn" : "bg-line-strong",
        )}
        style={{ width: `${Math.round(fraction * 100)}%` }}
      />
    </span>
  );
}

/** A duration in the units people read clocks in: `48m`, `6h 48m`, `2d 4h`.
 *
 *  This used to render tenths of an hour — `6.8h`, `1.2h`, `13.5h` — which is a unit nobody
 *  keeps time in: working out that 6.8h is a bit before seven o'clock is arithmetic the column
 *  was asking the operator to do while they were chasing money. Two units, largest first, and
 *  the second is dropped when it is zero. */
function duration(ms: number): string {
  const minutes = Math.max(1, Math.round(ms / 60_000));
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) {
    const rest = minutes % 60;
    return rest ? `${hours}h ${rest}m` : `${hours}h`;
  }
  const days = Math.floor(hours / 24);
  const rest = hours % 24;
  return rest ? `${days}d ${rest}h` : `${days}d`;
}

/** True when the buyer credited less than it quoted. */
/** Did this sale actually land under what the buyer quoted? Judged on the net (B19). */
function delta(sale: SaleRow): boolean {
  return (
    sale.quoted_price_cents !== null &&
    sale.quoted_price_cents > 0 &&
    sale.net_cents < sale.quoted_price_cents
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
  const buyers = useQuery({ queryKey: ["buyers"], queryFn: () => api.buyers(true) });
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
        <Field label="Buyer">
          <div className="w-[220px]">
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
          </div>
        </Field>

        <Field
          label="Their messages"
          hint="Congrats … Add 1$ · Account Received … · Freeze … No Add · the /settings balance panel"
        >
          <textarea
            className={cx(textareaClass, "min-h-[150px] font-mono text-[11.5px]")}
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
          <span className="text-[11.5px] text-muted">Nothing is written until you apply it.</span>
        </div>

        {found && (
          <div className="rounded-[7px] border border-line bg-sunken p-3 text-[12px] leading-relaxed">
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
