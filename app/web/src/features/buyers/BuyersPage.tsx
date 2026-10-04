/**
 * Buyers — configuration, and the marker tester.
 *
 * Every buyer is different: one wants a button pressed, one wants a bare forward, one pays
 * only once the account is signed out. All of that is configuration, not code, so adding the
 * fourth buyer costs a row in a table rather than a release (**B13**).
 *
 * The marker tester is the safety feature. Before a phrase is saved it is replayed against
 * every stored transcript, and the danger report says how many past replies it would newly
 * turn into a sale — those are accounts that would have been signed out. Saving a dangerous
 * marker turns live runs off for that buyer until someone reviews a dry run.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  api,
  type BuyerSource,
  type BuyerSummary,
  type MarkerRow,
  type MarkerTestResult,
} from "../../api/client";
import { STATE_WORD, accountName, effectiveDefault } from "../profile/accounts";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { useToast } from "../../components/toast";
import {
  Button,
  Callout,
  Checkbox,
  Dropdown,
  EmptyState,
  Field,
  Grid,
  ConfirmDialog,
  Modal,
  Page,
  PageFill,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  Row,
  SkeletonText,
  Stat,
  cx,
  humanWindow,
  inputClass,
  money,
  plural,
  problemOf,
  selectClass,
  useTicker,
} from "../../components/ui";
import { Tooltip } from "../../components/tooltip";

const KINDS = ["sold", "duplicate", "failed", "rejected", "blocked", "needs_2fa", "country_full"];

export function BuyersPage() {
  useTicker(60_000);
  const buyers = useQuery({ queryKey: ["buyers", false], queryFn: () => api.buyers() });
  // Only to know how many accounts exist: with one connected account a "by account" filter
  // is a control that can never change anything, so it is not drawn.
  const sellers = useQuery({ queryKey: ["sellers"], queryFn: api.sellers });
  const [open, setOpen] = useState<string | null>(null);
  /* `null` means "the operator has not chosen on this screen yet", which is different from
     "Any account" — the empty string. Until they do, the page follows the default account set
     on Profile, so a buyer's books, sales and offer counts are the ones belonging to the
     account the app actually speaks through. Choosing here stays sticky for the visit. */
  const [pickedAccount, setPickedAccount] = useState<string | null>(null);
  /* The connected account, not whichever row carries the flag: a signed-out account kept the
     default on this machine after a swap, so the page followed nobody and showed every
     account's figures added together (§159). */
  const accounts = sellers.data ?? [];
  const defaultAccount = effectiveDefault(accounts);
  const fromAccount = pickedAccount ?? defaultAccount?.phone ?? "";
  const setFromAccount = setPickedAccount;

  // One filter, because there is one control. The name search and "active only" were removed
  // with their inputs rather than left as state nothing can set: a filter with no way to
  // change it is a branch that can only ever take one path.
  const rows = useMemo(
    () =>
      (buyers.data ?? []).filter(
        (buyer) =>
          !fromAccount || buyer.sources.some((source) => source.phone === fromAccount),
      ),
    [buyers.data, fromAccount],
  );

  const all = buyers.data ?? [];
  const live = all.filter((buyer) => buyer.live_runs_enabled).length;
  // "Reachable" is the number that actually answers *can I sell to this?* — a buyer no
  // connected account can see is configuration, not a route to money.
  const reachable = all.filter((buyer) => buyer.sources.length > 0).length;
  const shared = all.filter((buyer) => buyer.sources.length > 1).length;
  const quoting = all.filter((buyer) => buyer.price_countries > 0).length;
  return (
    <Page>
      <PageHeader
        title="Buyers"
        actions={
          <Button onClick={() => buyers.refetch()} loading={buyers.isFetching}>
            <Icon.Refresh size={12} {...ICON} />
            Refresh
          </Button>
        }
        tools={
          /* The account picker, and nothing else.
             There are four buyers. A search box over four cards that are all on screen at once
             finds nothing you could not already see, and "active only" filtered a list where
             every row is active. Both went at the operator's request, along with the
             *Reachable through* label — the options say "Any account", "Md. Rakib", so the
             control names itself. `aria-label` carries the full sentence for a screen reader,
             which has no toolbar to look at. */
          accounts.length > 1 ? (
            /* The width lives on a wrapper, not on the select. `selectClass` builds on
               `inputClass`, which hard-codes `w-full` — so a `w-[190px]` beside it lost the
               cascade, the control stretched the whole toolbar and pushed itself onto a line
               of its own. Constraining the parent makes the select's own 100% mean 190px. */
            <span className="w-[190px] shrink-0">
              <select
                className={selectClass}
                aria-label="Show buyers reachable through"
                value={fromAccount}
                onChange={(event) => setFromAccount(event.target.value)}
              >
                {accounts.map((row) => (
                  <option key={row.phone} value={row.phone}>
                    {accountName(row)} · {STATE_WORD[row.state]}
                    {row.authorized && row.is_default ? " · default" : ""}
                  </option>
                ))}
                <option value="">Any account</option>
              </select>
            </span>
          ) : null
        }
      />

      <PageFill className="scroll-area">
        {buyers.isLoading ? (
          <Grid cols={2}>
            {[1, 2].map((index) => (
              <Panel key={index} title="Loading" loading skeleton={<SkeletonText lines={6} />}>
                <span />
              </Panel>
            ))}
          </Grid>
        ) : buyers.isError ? (
          <Panel
            title="Could not load buyers"
            error={buyers.error}
            onRetry={() => buyers.refetch()}
          >
            <span />
          </Panel>
        ) : rows.length === 0 ? (
          <EmptyState
            title={fromAccount ? "No buyer matches" : "No buyers configured"}
            hint={
              fromAccount
                ? "No buyer is reachable through that account. Choose Any account to see them all."
                : "Connect a Telegram account in Settings, then pick a bot out of its chat list."
            }
            icon={<Icon.Buyers size={18} {...ICON} />}
          />
        ) : (
          <div data-tour="buyers-grid" className="flex flex-col gap-3">
            <Grid cols={4}>
              <Stat label="Buyers" value={all.length} icon={<Icon.Buyers size={14} {...ICON} />} />
              <Stat
                label="Reachable"
                value={`${reachable} of ${all.length}`}
                icon={<Icon.Link size={14} {...ICON} />}
                tone={reachable ? "good" : "warn"}
              />
              <Stat
                label="Quoting prices"
                value={quoting}
                icon={<Icon.Prices size={14} {...ICON} />}
                tone={quoting ? "accent" : "neutral"}
              />
              <Stat
                label="Allowed to sell live"
                value={live}
                icon={<Icon.Sell size={14} {...ICON} />}
                tone={live ? "good" : "neutral"}
              />
            </Grid>

            {all.length > 0 && reachable === 0 && (
              <Callout tone="warn" icon={<Icon.Alert size={14} {...ICON} />}>
                No connected account has been scanned yet, so nothing here is proven reachable.
                Connect a Telegram account, or run a sync on one, and its buyers appear below.
              </Callout>
            )}
            {/* Following the default is a filter the operator did not set, so it says so —
                and only when it is actually hiding something. A buyer this account cannot
                reach still exists and still has sales; vanishing from the page without a word
                would read as the buyer being gone. */}
            {pickedAccount === null && defaultAccount && rows.length < all.length && (
              <p className="px-1 text-xs text-muted">
                Showing what{" "}
                <span className="font-medium text-ink">
                  {defaultAccount.label || defaultAccount.phone_masked}
                </span>{" "}
                can reach — the connected account. {all.length - rows.length} other{" "}
                {all.length - rows.length === 1 ? "buyer is" : "buyers are"} hidden.{" "}
                <button
                  type="button"
                  className="font-medium text-accent hover:underline"
                  onClick={() => setPickedAccount("")}
                >
                  Show every buyer
                </button>
              </p>
            )}
            {shared > 0 && (
              <p className="px-1 text-xs text-faint">
                {shared} {shared === 1 ? "buyer is" : "buyers are"} reachable from more than one
                account — shown once, with every route listed on the card.
              </p>
            )}

            <Grid cols={2}>
              {rows.map((buyer) => (
                <BuyerCard
                  key={buyer.key}
                  buyer={buyer}
                  selectedAccount={fromAccount}
                  onMarkers={() => setOpen(buyer.key)}
                />
              ))}
            </Grid>
          </div>
        )}
      </PageFill>

      {open && <MarkerPanel buyerKey={open} onClose={() => setOpen(null)} />}
    </Page>
  );
}

function BuyerCard({
  buyer,
  selectedAccount,
  onMarkers,
}: {
  buyer: BuyerSummary;
  /** The phone chosen in the "by account" filter, or "" for every account. Picks which
   *  account's books the card shows, because a buyer keeps separate books per account. */
  selectedAccount: string;
  onMarkers: () => void;
}) {
  // Our side of the books for the chosen account: its own sales and offers with this buyer.
  // With "any account" the card falls back to the all-time figures and the app's share.
  const mine = selectedAccount
    ? ((buyer.sales_by_account ?? []).find((row) => row.phone === selectedAccount) ?? {
        sales: 0,
        revenue_cents: 0,
        revenue_display: "$0.00",
        offers: 0,
      })
    : null;
  // With an account chosen, show that account's books; with "every account", the newest across
  // all of them (the flattened `their_*` fields the API already sends).
  const book = selectedAccount
    ? ((buyer.their_books ?? []).find((row) => row.seller_phone === selectedAccount) ?? null)
    : {
        seller_phone: null,
        seller_label: null,
        account_id: buyer.their_account_id,
        balance_cents: buyer.their_balance_cents,
        sold_count: buyer.their_sold_count,
        unverified_count: buyer.their_unverified_count,
        rank: buyer.their_rank,
        fetched_at: buyer.their_balance_at,
      };
  return (
    <Panel
      title={buyer.display_name}
      icon={<Icon.Buyers size={13} {...ICON} />}
      hint={buyer.bot_handle}
      className={cx(!buyer.active && "bg-sunken")}
      actions={
        <>
          <Pill
            value={buyer.active ? "active" : "inactive"}
            kind="plain"
            dot
            tone={buyer.active ? "good" : "neutral"}
          />
          <LiveRunsSwitch buyer={buyer} />
          <SettlementSwitch buyer={buyer} />
        </>
      }
      footer={<PinnedPeer buyer={buyer} />}
    >
      <div className="grid grid-cols-2 gap-x-4">
        <Row label="Short name">
          <ShortName buyer={buyer} />
        </Row>
        <Row label="Transport">{buyer.transport.replace(/_/g, " ")}</Row>
        {/* Two populations, never added together.
            A buyer keeps separate books per Telegram account and so does this card. The
            all-time figure includes accounts since deleted — `sellers.delete_account` keeps
            their sales on purpose — so after a swap it describes somebody the operator is no
            longer. Showing it alone put "263 sales" beside this buyer's own "31 accts". */}
        {/* The total leads, and the app's own share follows it.
            It was the other way round, and the leading figure was almost always 0: a hand sale
            has no observed seller, so it is not "sold by this app" and never will be. A card
            reading "0 · $0.00" over a buyer that has paid for 272 accounts is technically true
            and reads as a dead integration. Same correction as the Sales page (§126). */}
        <Row label="Sales">
          {mine ? (
            <span>
              {mine.sales}
              {" · "}
              {mine.sales > 0 && mine.revenue_cents === 0 ? (
                <Tooltip tip="This buyer has never stated an amount for these sales, so nothing can be totalled. The sales are real; the price is not on record." focusable>
                  <span
                    className="text-muted"
                  >
                    never priced
                  </span>
                </Tooltip>
              ) : (
                mine.revenue_display
              )}
              {buyer.sales_count !== mine.sales && (
                <Tooltip focusable tip={`${buyer.sales_count} all-time with this buyer through every account this installation has held, worth ${buyer.revenue_display}. Sales through a signed-out account and sales traceable to no account stay on the books deliberately.`}>
                  <span
                    className="ml-1.5 whitespace-nowrap text-xs text-faint"
                  >
                    of {buyer.sales_count} all-time
                  </span>
                </Tooltip>
              )}
            </span>
          ) : (
            <>
          <span>
            {buyer.sales_count}
            {" · "}
            {/* A buyer that pays without ever saying a figure earns `$0.00`, which on a card
                about money reads as a broken integration rather than as a fact about the
                buyer. BOT-STAR is 140 sales and 140 `price_source="unstated"`. Say which. */}
            {buyer.sales_count > 0 && buyer.revenue_cents === 0 ? (
              <Tooltip tip="This buyer has never stated an amount for any of these sales, so nothing can be totalled. The sales are real; the price is not on record." focusable>
                <span
                  className="text-muted"
                >
                  never priced
                </span>
              </Tooltip>
            ) : (
              buyer.revenue_display
            )}
          </span>
          {buyer.sales_count !== buyer.sales_count_here && (
            <Tooltip focusable tip={`${buyer.sales_count_here} of these were sold through a connected account this app still holds, worth ${buyer.revenue_display_here}. The rest are hand sales with no observed seller, and a deleted account's takings — both stay on the books deliberately.`}>
              <span
                className="ml-1.5 whitespace-nowrap text-xs text-faint"
              >
                {buyer.sales_count_here} by this app
              </span>
            </Tooltip>
          )}
            </>
          )}
          {buyer.refused_count > 0 && (
            <Tooltip focusable tip={`${buyer.refused_count} of the sales on the books were refused by this buyer after the hand-over, ${money(buyer.refused_cents)} that will not come (D62). They are counted above and void in money terms.`}>
              <span
                className="ml-1.5 whitespace-nowrap text-xs text-bad"
              >
                · {buyer.refused_count} refused
              </span>
            </Tooltip>
          )}
        </Row>
        <Row label="Offers">
          {mine ? (
            <>
              {mine.offers}
              {buyer.offers_count !== mine.offers && (
                <span className="ml-1.5 whitespace-nowrap text-xs text-faint">
                  of {buyer.offers_count} all-time
                </span>
              )}
            </>
          ) : (
            <>
              {buyer.offers_count}
              {buyer.offers_count !== buyer.offers_count_here && (
                <span className="ml-1.5 whitespace-nowrap text-xs text-faint">
                  {buyer.offers_count_here} by this app
                </span>
              )}
            </>
          )}
        </Row>
        <Row label="Verification">
          {buyer.verification_seconds ? humanWindow(buyer.verification_seconds) : "immediate"}
        </Row>
        <Row label="Price command">
          {buyer.commands?.prices ? (
            <code className="rounded bg-sunken px-1 font-mono text-xs">
              {buyer.commands.prices}
            </code>
          ) : (
            <span className="text-faint">none</span>
          )}
        </Row>
        <Row label="Prices">
          {buyer.price_countries > 0 ? (
            <>
              <span className="whitespace-nowrap">{plural(buyer.price_countries, "country", "countries")}</span>
              {buyer.best_price_cents !== null && (
                <span className="ml-1 whitespace-nowrap text-faint">up to {money(buyer.best_price_cents)}</span>
              )}
              {buyer.prices_observed_at && (
                <span className="ml-1 text-xs text-faint">
                  <RelativeTime value={buyer.prices_observed_at} />
                </span>
              )}
            </>
          ) : (
            <span className="text-faint">none read yet</span>
          )}
        </Row>
        {/* The day's trade with this buyer, from the record (D63): what its bot said in the
            last twenty-four hours, to any connected account, and when it last spoke. A card
            that showed all-time totals and an hour-old balance said nothing about *today* —
            nine refusals in one run were on no card at all. */}
        <Row label="Lately">
          {buyer.last_message_at ? (
            <span>
              <span className="whitespace-nowrap">
                {plural(buyer.lately_messages, "message")} in 24 h
              </span>
              {buyer.lately_received > 0 && <span className="ml-1 whitespace-nowrap text-info">· {buyer.lately_received} received</span>}
              {buyer.lately_sold > 0 && <span className="ml-1 whitespace-nowrap text-good">· {buyer.lately_sold} credited</span>}
              {buyer.lately_refused > 0 && <span className="ml-1 whitespace-nowrap text-bad">· {buyer.lately_refused} refused</span>}
              <span className="ml-1 whitespace-nowrap text-xs text-faint">
                · last <RelativeTime value={buyer.last_message_at} />
              </span>
            </span>
          ) : (
            <span className="text-faint">nothing on record</span>
          )}
        </Row>
        <Row label="Their account">
          {book?.account_id != null ? (
            <span className="font-mono tabular-nums">
              #{book.account_id}
              {book.rank && <span className="ml-1 whitespace-nowrap text-faint">{book.rank}</span>}
            </span>
          ) : (
            <span className="text-faint">{selectedAccount ? "not read here" : "not read"}</span>
          )}
        </Row>
        <Row label="Their balance">
          {book?.balance_cents != null ? (
            <span className="font-mono tabular-nums">
              {money(book.balance_cents)}
              {book.sold_count !== null && (
                <span className="ml-1 whitespace-nowrap text-faint">· {book.sold_count} accts</span>
              )}
              {book.unverified_count ? (
                <span className="ml-1 whitespace-nowrap text-faint">· {book.unverified_count} unverified</span>
              ) : null}
              {book.fetched_at && (
                <span className="ml-1 text-xs text-faint">
                  <RelativeTime value={book.fetched_at} />
                </span>
              )}
            </span>
          ) : (
            <span className="text-faint">{selectedAccount ? "not read here" : "not read"}</span>
          )}
        </Row>
      </div>

      <SourceStrip sources={buyer.sources} />

      <div className="mt-2.5 flex flex-wrap gap-1">
        {buyer.requires_sign_out && (
          <Tag tone="warn">will not credit until the account is signed out</Tag>
        )}
        {buyer.requires_2fa_password && <Tag tone="warn">asks for the 2FA password</Tag>}
      </div>

      {buyer.notes && <BuyerNotes text={buyer.notes} />}

      <Button size="sm" className="mt-2.5" onClick={onMarkers}>
        <Icon.Filter size={11} {...ICON} />
        Markers
      </Button>
    </Panel>
  );
}

/** The buyer's own rulebook in prose — how it is entered, where its prices are, and how it
 *  settles.
 *
 *  Four lines of it, and a way to read the rest. It was `line-clamp-4` and nothing else, so
 *  the sentence that says how a buyer pays stopped mid-word — *"pays only once our session is
 *  gone: 'To confirm the account, please l…"* — with no hover and nowhere to click. These
 *  notes run to 400–675 characters each and the part that gets cut is the end, which is where
 *  the conditions are.
 *
 *  The toggle appears only when there is something behind the clamp, measured rather than
 *  guessed from a character count — a note that happens to fit should not offer to expand
 *  itself. Measured only while clamped: open, the paragraph is its own full height and would
 *  report nothing to show, which would take the way back out with it.
 */
function BuyerNotes({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const [clipped, setClipped] = useState(false);
  const ref = useRef<HTMLParagraphElement>(null);

  useEffect(() => {
    if (open) return;
    const element = ref.current;
    if (!element) return;
    const measure = () => setClipped(element.scrollHeight > element.clientHeight + 1);
    measure();
    // The cards are a responsive grid, so the same note is clipped at one width and not at
    // the next. Nothing else on the page re-renders on a resize.
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [text, open]);

  return (
    <>
      <p
        ref={ref}
        className={cx(
          "mt-2.5 whitespace-pre-line break-words text-xs leading-relaxed text-muted",
          !open && "line-clamp-4",
        )}
      >
        {text}
      </p>
      {clipped && (
        <button
          type="button"
          // `block`, because the *Markers* button below is an inline-flex one and the two sat
          // on the same line with this one behind it.
          className="mt-1 block text-xs font-medium text-accent hover:underline"
          onClick={() => setOpen((current) => !current)}
        >
          {open ? "Show less" : "Read the rest"}
        </button>
      )}
    </>
  );
}

/**
 * Where this buyer's data comes from — the connected accounts that can actually reach it.
 *
 * This is the one thing a single-account build never had to answer and a multi-account one
 * cannot avoid. The alternative designs were worse: one card per account duplicates a buyer
 * that is genuinely one buyer, and a bare count ("2 accounts") tells you the number without
 * telling you *which*, which is exactly what you want to know when one of them is failing.
 * So: faces inline, names on demand. Progressive disclosure, and no card grows a list.
 *
 * An empty list is drawn, not skipped. "No account can reach this" is information — it is why
 * a configured buyer never receives anything — and hiding it makes the buyer look fine.
 */
function SourceStrip({ sources }: { sources: BuyerSource[] }) {
  if (sources.length === 0) {
    return (
      <p className="mt-2.5 flex items-center gap-1.5 rounded-[6px] bg-sunken px-2.5 py-1.5 text-xs text-muted">
        <Icon.Alert size={12} {...ICON} className="shrink-0 text-warn" />
        No connected account has this chat yet
      </p>
    );
  }

  const shown = sources.slice(0, 3);
  return (
    <div className="mt-2.5">
      <Dropdown
        width={260}
        align="left"
        menu={false}
        label="The accounts this buyer is reached through"
        trigger={({ open, toggle }) => (
          <button
            type="button"
            onClick={toggle}
            aria-expanded={open}
            className={cx(
              "press flex w-full items-center gap-2 rounded-[6px] px-2.5 py-1.5 text-left text-xs ring-1 transition-colors",
              open ? "bg-accent-soft text-accent ring-accent" : "bg-sunken text-muted ring-line hover:text-ink",
            )}
          >
            <span className="flex -space-x-1.5">
              {shown.map((source) => (
                <SourceAvatar key={source.phone} source={source} />
              ))}
            </span>
            <span className="truncate">
              {sources.length === 1
                ? `Through ${sources[0].label}`
                : `Available through ${sources.length} accounts`}
            </span>
            <Icon.ChevronDown size={12} {...ICON} className="ml-auto shrink-0" />
          </button>
        )}
      >
        {() => (
          <ul className="py-1">
            {sources.map((source) => (
              <li key={source.phone} className="flex items-center gap-2.5 px-3 py-1.5">
                <SourceAvatar source={source} size={22} />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium text-ink">{source.label}</p>
                  <p className="truncate text-xs text-faint">
                    {source.username ? `@${source.username}` : source.phone_masked}
                    {source.seen_at && (
                      <>
                        {" · seen "}
                        <RelativeTime value={source.seen_at} />
                      </>
                    )}
                  </p>
                </div>
                {!source.active && <Pill size="sm" kind="plain" tone="neutral" value="paused" />}
                {!source.authorized && <Pill size="sm" kind="plain" tone="bad" value="reconnect" />}
              </li>
            ))}
          </ul>
        )}
      </Dropdown>
    </div>
  );
}

function SourceAvatar({ source, size = 18 }: { source: BuyerSource; size?: number }) {
  const [broken, setBroken] = useState(false);
  if (source.has_photo && !broken) {
    return (
      <img
        src={api.sellerPhotoUrl(source.phone, source.photo_at)}
        alt=""
        onError={() => setBroken(true)}
        className="shrink-0 rounded-full object-cover ring-1 ring-surface"
        style={{ width: size, height: size }}
      />
    );
  }
  // Same hue-from-phone stand-in the accounts page uses, so one account looks like itself
  // wherever it appears.
  const hue = [...source.phone].reduce((total, char) => total + char.charCodeAt(0), 0) % 360;
  return (
    <span
      className="flex shrink-0 items-center justify-center rounded-full text-2xs font-semibold ring-1 ring-surface"
      style={{
        width: size,
        height: size,
        backgroundColor: `hsl(${hue} 45% 86%)`,
        color: `hsl(${hue} 55% 30%)`,
      }}
    >
      {(source.label || source.phone_masked).trim().charAt(0).toUpperCase()}
    </span>
  );
}

function Tag({ tone, children }: { tone: "warn" | "neutral"; children: React.ReactNode }) {
  return (
    <span
      className={cx(
        "rounded px-1.5 py-0.5 text-xs font-medium",
        tone === "warn" ? "bg-warn-soft text-warn" : "bg-neutral-soft text-neutral",
      )}
    >
      {children}
    </span>
  );
}

/* ====================================================================== markers */

function MarkerPanel({ buyerKey, onClose }: { buyerKey: string; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();

  const [kind, setKind] = useState("sold");
  const [pattern, setPattern] = useState("");
  const [isRegex, setIsRegex] = useState(false);
  const [danger, setDanger] = useState<MarkerTestResult | null>(null);
  const [retiring, setRetiring] = useState<MarkerRow | null>(null);

  const markers = useQuery({
    queryKey: ["markers", buyerKey],
    queryFn: () => api.markers(buyerKey),
  });

  const test = useMutation({
    // The result is tagged with the pattern it was for. Editing the pattern clears the
    // danger report — but an in-flight test for the *previous* pattern would then land and
    // set it again, re-enabling Save for something that had never been tested. This is the
    // mechanism guarding sign-out classification, so a stale pass is the wrong kind of bug.
    mutationFn: async () => {
      const asked = { kind, pattern, is_regex: isRegex };
      return { asked, result: await api.testMarker(buyerKey, asked) };
    },
    onSuccess: ({ asked, result }) => {
      if (asked.pattern === pattern && asked.kind === kind && asked.is_regex === isRegex) {
        setDanger(result);
      }
    },
    onError: (error) => toast.error("Could not test that", problemOf(error)?.detail),
  });

  const retire = useMutation({
    mutationFn: (id: number) => api.retireMarker(buyerKey, id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["markers", buyerKey] });
      queryClient.invalidateQueries({ queryKey: ["buyers"] });
      toast.success(
        "Marker retired",
        "It is kept, not deleted, so past verdicts stay traceable. Live runs are off until a dry run is reviewed.",
      );
    },
    onError: (error) => toast.error("Could not retire that", problemOf(error)?.detail),
  });

  const save = useMutation({
    mutationFn: () => api.addMarker(buyerKey, { kind, pattern, is_regex: isRegex }),
    onSuccess: () => {
      const wasDangerous = danger?.is_dangerous;
      setPattern("");
      setDanger(null);
      queryClient.invalidateQueries({ queryKey: ["markers", buyerKey] });
      queryClient.invalidateQueries({ queryKey: ["buyers"] });
      toast.success(
        "Marker saved",
        wasDangerous
          ? "Live runs are off for this buyer until a dry run is reviewed."
          : `${buyerKey} will now recognise that reply.`,
      );
    },
    onError: (error) => toast.error("Could not save that", problemOf(error)?.detail),
  });

  const columns: Column<MarkerRow>[] = [
    {
      key: "kind",
      header: "Kind",
      width: "112px",
      filter: "select",
      value: (row) => row.kind,
      render: (row) => (
        <Pill
          value={row.kind}
          kind="plain"
          tone={row.kind === "sold" ? "good" : row.kind === "duplicate" ? "info" : "neutral"}
        />
      ),
    },
    {
      key: "pattern",
      header: "Pattern",
      filter: "text",
      value: (row) => row.pattern,
      render: (row) => <span className="font-mono text-xs">{row.pattern}</span>,
    },
    {
      key: "match",
      header: "Match",
      width: "64px",
      value: (row) => (row.is_regex ? "regex" : "text"),
      render: (row) => (
        <span className="text-xs text-faint">{row.is_regex ? "regex" : "text"}</span>
      ),
    },
    {
      key: "source",
      header: "Source",
      width: "84px",
      filter: "select",
      value: (row) => row.source,
      render: (row) => <span className="text-xs text-faint">{row.source}</span>,
    },
    {
      key: "retire",
      header: "",
      width: "78px",
      render: (row) =>
        row.retired_at ? (
          <span className="text-xs text-faint">retired</span>
        ) : (
          <Button
            size="sm"
            variant="ghost"
            loading={retire.isPending && retire.variables === row.id}
            onClick={() => setRetiring(row)}
          >
            Retire
          </Button>
        ),
    },
  ];

  return (
    <Modal
      width="lg"
      title={`Markers — ${buyerKey}`}
      subtitle="Evaluation order is fixed: duplicate → blocked → needs 2FA → country full → failed → rejected → sold. A reply that matches nothing is unknown, and unknown never destroys anything."
      icon={<Icon.Filter size={16} {...ICON} />}
      onClose={onClose}
      footer={<Button onClick={onClose}>Close</Button>}
    >
      <div className="max-h-[240px] overflow-hidden rounded-[6px] border border-line">
        <DataTable
          rows={markers.data ?? []}
          columns={columns}
          getKey={(row) => row.id}
          loading={markers.isLoading}
          sl={false}
          controls={false}
          dense
          empty={
            <EmptyState
              title="No markers yet"
              hint="Every reply will classify as unknown — which is safe, and sells nothing."
              icon={<Icon.Filter size={16} {...ICON} />}
              compact
            />
          }
        />
      </div>

      <section className="mt-3 rounded-[6px] border border-line p-3">
        <h3 className="text-base font-semibold text-ink">Add a marker</h3>
        <div className="mt-2 grid gap-2.5 sm:grid-cols-[144px_1fr_auto]">
          <Field label="Kind">
            <select
              className={selectClass}
              value={kind}
              onChange={(event) => {
                setKind(event.target.value);
                setDanger(null);
              }}
            >
              {KINDS.map((option) => (
                <option key={option} value={option}>
                  {option.replace(/_/g, " ")}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Pattern">
            <input
              className={inputClass}
              value={pattern}
              onChange={(event) => {
                setPattern(event.target.value);
                setDanger(null);
              }}
              placeholder="congrats .* add"
            />
          </Field>
          <div className="flex items-end pb-[2px]">
            <label className="inline-flex h-[28px] cursor-pointer items-center gap-1.5 text-sm text-muted">
              <Checkbox
                checked={isRegex}
                onChange={(next) => {
                  setIsRegex(next);
                  setDanger(null);
                }}
              />
              regex
            </label>
          </div>
        </div>

        <div className="mt-2.5 flex items-center gap-2">
          <Button loading={test.isPending} disabled={!pattern.trim()} onClick={() => test.mutate()}>
            <Icon.Secure size={12} {...ICON} />
            Test against every transcript
          </Button>
          <Button
            variant="primary"
            loading={save.isPending}
            disabled={!danger}
            onClick={() => save.mutate()}
            title={danger ? undefined : "Test it first — that is the point of the tester"}
          >
            <Icon.Check size={12} {...ICON} />
            Save
          </Button>
        </div>

        {danger && (
          <div
            className={cx(
              "mt-2.5 rounded-[6px] p-2.5",
              danger.is_dangerous ? "bg-bad-soft" : "bg-sunken",
            )}
          >
            <p
              className={cx(
                "flex items-start gap-1.5 text-sm leading-relaxed",
                danger.is_dangerous ? "font-medium text-bad" : "text-muted",
              )}
            >
              {danger.is_dangerous ? (
                <Icon.Alert size={13} {...ICON} className="mt-px shrink-0" />
              ) : (
                <Icon.Check size={13} {...ICON} className="mt-px shrink-0 text-good" />
              )}
              {danger.is_dangerous
                ? `${danger.newly_destructive} past repl${danger.newly_destructive === 1 ? "y" : "ies"} would newly become a sale — those accounts would have been signed out.`
                : `Checked ${danger.total_checked} transcript(s); nothing would newly become a sale.`}
            </p>
            {danger.changed.length > 0 && (
              <ul className="mt-1.5 space-y-0.5 font-mono text-xs text-muted">
                {danger.changed.slice(0, 6).map((change) => (
                  <li key={change.offer_id as number} className="truncate">
                    #{String(change.offer_id)} {String(change.before)} → {String(change.after)}:{" "}
                    {String(change.excerpt)}
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-1.5 text-xs text-muted">
              Saving turns live runs off for this buyer until a dry run is reviewed again.
            </p>
          </div>
        )}
      </section>

      {retiring && (
        <ConfirmDialog
          tone="danger"
          title={`Retire this ${retiring.kind} marker?`}
          confirmLabel="Retire it"
          loading={retire.isPending}
          onCancel={() => setRetiring(null)}
          onConfirm={() => {
            retire.mutate(retiring.id);
            setRetiring(null);
          }}
          body={
            <div className="space-y-2 text-base leading-relaxed">
              <p className="font-mono text-sm text-ink">{retiring.pattern}</p>
              <p className="text-muted">
                It is retired, not deleted, so every past verdict can still be traced to the
                rules that produced it (**N4**). Replies it used to match will classify as{" "}
                <span className="font-medium text-ink">unknown</span> from now on — which
                changes nothing and asks a person.
              </p>
              <p className="text-muted">
                Live runs for {buyerKey} turn off until a dry run is reviewed again.
              </p>
            </div>
          }
        />
      )}
    </Modal>
  );
}


/**
 * The switch that decides whether a run may sign accounts out.
 *
 * `live_runs_enabled` had no setter anywhere: the service function existed, no route called
 * it, and every other write set it to `False` (the seed, a marker edit, attaching a buyer).
 * It could only go False → False, so the whole automated selling path was unreachable —
 * three separate places refused a live run without it, and the Getting-Started step "Turn
 * live runs on" pointed at this page, which could only display it.
 *
 * Turning it **on** is the direction that costs something, so that is the direction that
 * asks. Turning it off is always safe and takes effect immediately.
 */
/** The buyer's name where a column has no room for `display_name`.
 *
 *  Editable here because it is a **preference**, not a fact. *BOT - STAR* to *Bot star* is a
 *  rule anyone would agree on; *TG GET* to *Tg_gete* is what this operator wants to read, and
 *  a preference belongs somewhere they can change it rather than in a function they cannot.
 *  Inventory's *Worth* cell is the one place it shows: a hundred and fifty pixels, on every
 *  row, where `TG-LioN | API` truncates to `TG-LioN | A…`.
 *
 *  Emptying it is allowed and means *use the display name* — so this can never leave the cell
 *  blank, only put the long name back. */
function ShortName({ buyer }: { buyer: BuyerSummary }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [draft, setDraft] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: (value: string) => api.patchBuyer(buyer.key, { short_name: value }),
    onSuccess: (updated) => {
      setDraft(null);
      queryClient.invalidateQueries({ queryKey: ["buyers"] });
      toast.success(
        "Short name saved",
        updated.short_name
          ? `Inventory's Worth column now reads ${updated.short_name}.`
          : `Cleared — Inventory falls back to ${updated.display_name}.`,
      );
    },
    onError: (error) => {
      setDraft(null);
      toast.error("Could not save that", problemOf(error)?.detail);
    },
  });

  const current = buyer.short_name ?? "";
  const value = draft ?? current;

  return (
    <Tooltip tip="How this buyer is drawn in Inventory's Worth column. Empty falls back to the full name.">
      <input
        aria-label={`Short name for ${buyer.display_name}`}
        value={value}
        maxLength={40}
        placeholder={buyer.display_name}
        disabled={save.isPending}
        onChange={(event) => setDraft(event.target.value)}
        onBlur={() => {
          if (draft === null || draft.trim() === current) {
            setDraft(null);
            return;
          }
          save.mutate(draft.trim());
        }}
        onKeyDown={(event) => {
          if (event.key === "Enter") event.currentTarget.blur();
          // Escape reverts, the way the Inventory note cell does — one gesture for "no".
          if (event.key === "Escape") {
            setDraft(null);
            event.currentTarget.blur();
          }
        }}
        className={cx(
          inputClass,
          "h-[22px] w-full max-w-[150px] px-1.5 text-sm",
          save.isPending && "opacity-60",
        )}
      />
    </Tooltip>
  );
}

function LiveRunsSwitch({ buyer }: { buyer: BuyerSummary }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [confirming, setConfirming] = useState(false);

  const set = useMutation({
    mutationFn: (enabled: boolean) => api.patchBuyer(buyer.key, { live_runs_enabled: enabled }),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ["buyers"] });
      queryClient.invalidateQueries({ queryKey: ["onboarding"] });
      toast.success(
        updated.live_runs_enabled ? "Live runs are on" : "Live runs are off",
        updated.live_runs_enabled
          ? `${buyer.display_name} runs can now sign accounts out. Each live run still asks you to type the buyer's name.`
          : `Runs against ${buyer.display_name} destroy nothing.`,
      );
    },
    onError: (error) => toast.error("Could not change that", problemOf(error)?.detail),
  });

  return (
    <>
      <Tooltip tip={
          buyer.active
            ? buyer.live_runs_enabled
              ? "This buyer can sign accounts out. Click to turn it off."
              : "Runs against this buyer destroy nothing. Click to allow live runs."
            : "An inactive buyer cannot have live runs."
        }>
        <button
          type="button"
          disabled={set.isPending || !buyer.active}
          onClick={() => (buyer.live_runs_enabled ? set.mutate(false) : setConfirming(true))}
          className={cx(
            "rounded-full px-2 py-0.5 text-xs font-medium ring-1 transition-colors",
            buyer.live_runs_enabled
              ? "bg-warn-soft text-warn ring-warn-line"
              : "bg-sunken text-muted ring-line",
            !buyer.active && "cursor-not-allowed opacity-60",
          )}
        >
          {buyer.live_runs_enabled ? "live" : "dry only"}
        </button>
      </Tooltip>

      {confirming && (
        <ConfirmDialog
          tone="danger"
          title={`Allow live runs to ${buyer.display_name}?`}
          confirmLabel="Allow live runs"
          phrase={buyer.display_name}
          loading={set.isPending}
          onCancel={() => setConfirming(false)}
          onConfirm={() => {
            setConfirming(false);
            set.mutate(true);
          }}
          body={
            <div className="space-y-2 text-base leading-relaxed">
              <p>
                A live run to {buyer.display_name} hands each account over and then{" "}
                <span className="text-bad">signs it out, deleting its session file
                permanently.</span>
              </p>
              <p className="text-muted">
                Do this only after a dry run whose transcripts you have read. Every live run
                still asks you to type the buyer's name, and any marker or dialogue change turns
                this back off (**C1**).
              </p>
            </div>
          }
        />
      )}
    </>
  );
}


/**
 * The other switch a live run answers to — and the one that had no handle at all.
 *
 * `live_runs_enabled` says *this buyer's runs may be real*. `supports_automated_settlement`
 * says *this app may finish the sale here without a person*: write the sale, then sign our
 * device out. A run needs **both** (**D53**), and this one was rendered here as a read-only
 * tag reading "settles manually" — no field on the patch schema, no route, nothing to press.
 *
 * Which made NewOne Receiver unsellable through the product. It is seeded manual-settlement
 * (**D20**), §272 built its real hand-over over its own HTTP backend, and §274 named flipping
 * this as the next step *on this page*. The operator turned live runs on, found no second
 * switch, and the sell screen kept answering "settles manually in v1" with no confirm token —
 * no option to sell to this buyer at all.
 *
 * Same shape as its neighbour: turning it **on** asks, turning it off is immediate. Unlike
 * live runs, a marker edit does **not** turn this back off — it is about settling unattended,
 * not about the rules a dry run read.
 */
function SettlementSwitch({ buyer }: { buyer: BuyerSummary }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [confirming, setConfirming] = useState(false);

  const set = useMutation({
    mutationFn: (enabled: boolean) =>
      api.patchBuyer(buyer.key, { supports_automated_settlement: enabled }),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ["buyers"] });
      queryClient.invalidateQueries({ queryKey: ["onboarding"] });
      toast.success(
        updated.supports_automated_settlement ? "Settles automatically" : "Settles by hand",
        updated.supports_automated_settlement
          ? `A run to ${buyer.display_name} can now write the sale and sign the account out on its own.`
          : `${buyer.display_name} sales are completed by hand from Inventory.`,
      );
    },
    onError: (error) => toast.error("Could not change that", problemOf(error)?.detail),
  });

  return (
    <>
      <Tooltip tip={
          buyer.active
            ? buyer.supports_automated_settlement
              ? "A run settles this buyer's sales on its own. Click to hand settlement back."
              : "Sales here are completed by hand. Click to let runs settle them."
            : "An inactive buyer cannot settle automatically."
        }>
        <button
          type="button"
          disabled={set.isPending || !buyer.active}
          onClick={() =>
            buyer.supports_automated_settlement ? set.mutate(false) : setConfirming(true)
          }
          className={cx(
            "rounded-full px-2 py-0.5 text-xs font-medium ring-1 transition-colors",
            buyer.supports_automated_settlement
              ? "bg-warn-soft text-warn ring-warn-line"
              : "bg-sunken text-muted ring-line",
            !buyer.active && "cursor-not-allowed opacity-60",
          )}
        >
          {buyer.supports_automated_settlement ? "auto-settle" : "settles by hand"}
        </button>
      </Tooltip>

      {confirming && (
        <ConfirmDialog
          tone="danger"
          title={`Let runs settle ${buyer.display_name} sales?`}
          confirmLabel="Allow automatic settlement"
          phrase={buyer.display_name}
          loading={set.isPending}
          onCancel={() => setConfirming(false)}
          onConfirm={() => {
            setConfirming(false);
            set.mutate(true);
          }}
          body={
            <div className="space-y-2 text-base leading-relaxed">
              <p>
                Until now a sale to {buyer.display_name} was finished by a person. With this on,
                a run writes the sale and then{" "}
                <span className="text-bad">signs our device out by itself, deleting the
                session file permanently.</span>
              </p>
              <p className="text-muted">
                Turn this on once you have watched one sale to this buyer go through and seen
                what it answers. Live runs must be on too, and every live run still asks you to
                type the buyer's name.
              </p>
            </div>
          }
        />
      )}
    </>
  );
}


/**
 * The pinned peer id, and the deliberate act of changing it.
 *
 * A buyer is identified by its resolved id, never its handle (**B13**, **N1**): a deleted
 * bot's `@handle` can be re-registered by anyone, and this system hands login codes to
 * whatever answers. OPERATIONS §3 has a playbook entry for a handle that starts resolving
 * somewhere new — *"do not re-pin without checking. Confirm out of band, then re-pin
 * deliberately"* — and there was no way to re-pin at all.
 */
function PinnedPeer({ buyer }: { buyer: BuyerSummary }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(String(buyer.peer_id ?? ""));

  const pin = useMutation({
    mutationFn: () => api.pinPeer(buyer.key, Number(value)),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ["buyers"] });
      setEditing(false);
      toast.success("Peer pinned", `${updated.display_name} is now peer ${updated.peer_id}.`);
    },
    onError: (error) => toast.error("Could not pin that", problemOf(error)?.detail),
  });

  if (editing) {
    return (
      <span className="flex items-center gap-1.5">
        <input
          aria-label={`Peer id for ${buyer.display_name}`}
          className={cx(inputClass, "h-[24px] w-[150px] font-mono text-xs")}
          value={value}
          autoFocus
          inputMode="numeric"
          onChange={(event) => setValue(event.target.value.replace(/[^0-9]/g, ""))}
        />
        <Button
          size="sm"
          loading={pin.isPending}
          disabled={!value || value === String(buyer.peer_id)}
          onClick={() => pin.mutate()}
        >
          Pin
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>
          Cancel
        </Button>
      </span>
    );
  }

  return (
    <span className="flex items-center gap-1.5">
      {buyer.peer_id ? (
        <>
          Pinned to peer <span className="font-mono">{buyer.peer_id}</span>
          {!buyer.peer_pinned_at && <span className="text-warn">(never confirmed)</span>}
        </>
      ) : (
        <span className="text-warn">
          Not pinned to a peer id — it cannot be talked to safely until it is.
        </span>
      )}
      <Tooltip tip="Only after confirming out of band. A handle that resolves somewhere new may be a theft in progress.">
        <button
          type="button"
          onClick={() => setEditing(true)}
          className="text-xs text-accent underline-offset-2 hover:underline"
        >
          change
        </button>
      </Tooltip>
    </span>
  );
}
