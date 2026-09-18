/**
 * One connected account, in full: who it is, how it is doing, what it holds and what it
 * reaches — and every conversation it can open, readable in place.
 *
 * A route rather than a drawer because it holds a table of its own and a drawer of its own,
 * and because a route is linkable: the health banner on the accounts page deep-links to the
 * account that broke. Keyed by phone, because the whole API already is.
 *
 * Four tabs. Sync history was a tab of its own and read like a log nobody opens; it now sits
 * at the foot of Overview, where "when did this last run" is asked. Buyer history — what the
 * buyers' bots said to this account and what their price channels posted, on record — is a
 * tab because it is a table of its own with its own filters (**D39**).
 */

import type { ReactNode } from "react";
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";

import { api, ApiError } from "../../api/client";
import type {
  AccountConversation,
  BuyerChannelPostRow,
  BuyerMessageRow,
  SellerHistory,
  SellerRow,
  SyncRun,
} from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Age,
  Button,
  Callout,
  ConfirmDialog,
  Dropdown,
  EmptyState,
  ErrorState,
  IconButton,
  MenuDivider,
  MenuItem,
  Page,
  PageFill,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  Row,
  SearchInput,
  Segmented,
  SkeletonText,
  cx,
  downloadFile,
  money,
  problemOf,
  useTicker,
} from "../../components/ui";
import type { Tone } from "../../components/ui";
import { Pagination } from "../../components/table";
import { ConnectAccountModal, DialogPicker } from "./ConnectAccount";
import { ConversationDrawer } from "./ConversationDrawer";
import { EditSellerModal, SellerAvatar } from "./ProfilePage";
import { Tooltip } from "../../components/tooltip";

type Tab = "overview" | "conversations" | "history" | "dialogs";

/** The tab as it is spelled in the address bar. `overview` has no segment of its own, so
 *  `/profile/+8801…` stays the account's address and the three others hang off it. */
const TAB_PATH: Record<Tab, string> = {
  overview: "",
  conversations: "conversations",
  history: "buyer-history",
  dialogs: "bots-and-channels",
};
const TAB_OF_PATH = Object.fromEntries(
  Object.entries(TAB_PATH).map(([tab, path]) => [path, tab as Tab]),
) as Record<string, Tab>;

/** A panel that meets the frame, in two shapes.
 *
 *  The same reasoning the Inventory table's `flush` panel already keeps: a 12px gutter of
 *  app colour between a panel's own border and the rail reads as a misalignment rather than
 *  as breathing room, and a rounded corner against the window's straight edge reads as a
 *  mistake. So the radius, the outer border and the shadow all go — there is nothing left
 *  for them to separate the panel from.
 *
 *  `FLUSH` is for a panel that *is* the window: it has no border at all, because the
 *  topbar above it and the status strip below already draw one.
 *
 *  `SECTION` is for a panel stacked with others down a scrolling column: it keeps the
 *  hairline underneath, which is the only thing dividing it from the next. The sides are
 *  set with `border-x-0`/`border-t-0` rather than `border-0` because those are different
 *  properties from `border-b` — `border-0` and `border-b` are the same one, and which of
 *  the two wins is then down to the order Tailwind happened to emit them in. */
const FLUSH = "rounded-none border-0 shadow-none";
const SECTION = "rounded-none border-x-0 border-t-0 border-b border-line shadow-none";

const STATE_TONE: Record<string, Tone> = {
  connected: "good",
  paused: "neutral",
  cooldown: "warn",
  needs_reconnect: "bad",
  error: "bad",
};

const ROLE_LABEL: Record<string, string> = {
  prices: "Prices only",
  offers: "Offers only",
  both: "Prices & offers",
};

export function AccountDetailPage() {
  useTicker(30_000);
  const { phone = "" } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const toast = useToast();

  // The tab comes from the address, so it survives a reload, answers Back, and can be
  // sent to somebody. An unknown segment falls back to Overview rather than drawing nothing.
  const { tab: tabPath = "" } = useParams();
  const tab: Tab = TAB_OF_PATH[tabPath] ?? "overview";
  const setTab = (next: Tab) =>
    navigate(`/profile/${encodeURIComponent(phone)}${TAB_PATH[next] ? `/${TAB_PATH[next]}` : ""}`);

  // Which kind of chat the Conversations tab is showing. It lives here rather than inside
  // that tab so the breakdown on Overview can open it already filtered — clicking *Bots 9*
  // and landing on all 89 chats is a click that did nothing.
  const [convType, setConvType] = useState("");
  const [reconnecting, setReconnecting] = useState(false);
  const [editing, setEditing] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const seller = useQuery({
    queryKey: ["seller", phone],
    queryFn: () => api.seller(phone),
    retry: (count, error) => !(error instanceof ApiError && error.problem.status === 404) && count < 2,
  });
  const data = seller.data;

  const sync = useMutation({
    mutationFn: () => api.syncSeller(phone),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["seller", phone] });
      queryClient.invalidateQueries({ queryKey: ["seller-sync-runs", phone] });
      toast.success("Checking now", "This account will refresh in a moment.");
    },
    onError: (error) => toast.error("Could not sync", problemOf(error)?.detail),
  });
  const pause = useMutation({
    mutationFn: (active: boolean) => api.patchSeller(phone, { active }),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ["seller", phone] });
      queryClient.invalidateQueries({ queryKey: ["sellers"] });
      toast.success(updated.active ? "Resumed" : "Paused", updated.state_detail);
    },
    onError: (error) => toast.error("Could not change that", problemOf(error)?.detail),
  });
  const disconnect = useMutation({
    mutationFn: () => api.sellerDisconnect(phone),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["sellers"] });
      toast.success("Disconnected", "The Telegram session was not signed out.");
      navigate("/profile");
    },
    onError: (error) => toast.error("Could not disconnect", problemOf(error)?.detail),
  });
  const remove = useMutation({
    mutationFn: () => api.sellerDelete(phone),
    onSuccess: () => {
      queryClient.removeQueries({ queryKey: ["seller", phone] });
      queryClient.invalidateQueries({ queryKey: ["sellers"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      queryClient.invalidateQueries({ queryKey: ["buyers"] });
      toast.success(
        "Account deleted",
        "It and everything recorded through it are gone from this app. Telegram was not signed out.",
      );
      navigate("/profile");
    },
    onError: (error) => toast.error("Could not delete", problemOf(error)?.detail),
  });
  const importHistory = useMutation({
    mutationFn: () => api.startSellerHistorySync(phone),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["seller-sync-runs", phone] });
      toast.success(
        "Importing buyer history",
        "Reading what the buyers said to this account — 90 days the first time, only what is new after.",
      );
    },
    onError: (error) => toast.error("Could not import", problemOf(error)?.detail),
  });

  if (seller.isError && seller.error instanceof ApiError && seller.error.problem.status === 404) {
    return (
      <Page>
        <PageHeader title="Account" />
        <PageFill>
          <EmptyState
            title="No such connected account"
            hint="It may have been disconnected."
            icon={<Icon.Phone size={16} {...ICON} />}
            action={
              <Button size="sm" variant="primary" onClick={() => navigate("/profile")}>
                Back to Telegram accounts
              </Button>
            }
          />
        </PageFill>
      </Page>
    );
  }

  const needsReconnect = data?.state === "needs_reconnect";
  const name = data?.label || data?.phone_masked || phone;

  return (
    <Page>
      <PageHeader
        title={name}
        subtitle={
          <button className="press inline-flex items-center gap-1 hover:text-ink" onClick={() => navigate("/profile")}>
            <Icon.ChevronLeft size={11} {...ICON} />
            Telegram accounts
            <span className="mx-1 text-faint">›</span>
            <span className="text-muted">{name}</span>
          </button>
        }
        actions={
          data && (
            <>
              {needsReconnect ? (
                <Button variant="primary" onClick={() => setReconnecting(true)}>
                  <Icon.Refresh size={12} {...ICON} />
                  Reconnect
                </Button>
              ) : (
                <Button loading={sync.isPending} disabled={data.state === "cooldown"} onClick={() => sync.mutate()}>
                  <Icon.Refresh size={12} {...ICON} />
                  Sync now
                </Button>
              )}
              <Dropdown
                width={210}
                trigger={({ open, toggle }) => (
                  <IconButton label="More actions" active={open} onClick={toggle}>
                    <Icon.More size={16} {...ICON} />
                  </IconButton>
                )}
              >
                {(close) => (
                  <div className="py-1">
                    <MenuItem icon={<Icon.Guide size={13} {...ICON} />} onClick={() => { close(); setEditing(true); }}>
                      Rename or set role
                    </MenuItem>
                    <MenuItem
                      icon={data.active ? <Icon.Clock size={13} {...ICON} /> : <Icon.Play size={13} {...ICON} />}
                      disabled={!data.authorized || pause.isPending}
                      onClick={() => { close(); pause.mutate(!data.active); }}
                    >
                      {data.active ? "Pause" : "Resume"}
                    </MenuItem>
                    <MenuItem
                      icon={<Icon.History size={13} {...ICON} />}
                      disabled={!data.authorized || importHistory.isPending}
                      onClick={() => { close(); importHistory.mutate(); }}
                    >
                      Import buyer history (90 days)
                    </MenuItem>
                    <MenuItem
                      icon={<Icon.Copy size={13} {...ICON} />}
                      onClick={() => {
                        close();
                        navigator.clipboard?.writeText(data.phone).catch(() => undefined);
                        toast.success("Copied", "Phone number on the clipboard.");
                      }}
                    >
                      Copy phone number
                    </MenuItem>
                    <MenuDivider />
                    <MenuItem icon={<Icon.Link size={13} {...ICON} />} tone="danger" onClick={() => { close(); setDisconnecting(true); }}>
                      Disconnect (keep its record)
                    </MenuItem>
                    <MenuItem icon={<Icon.Delete size={13} {...ICON} />} tone="danger" onClick={() => { close(); setDeleting(true); }}>
                      Delete account and its record
                    </MenuItem>
                  </div>
                )}
              </Dropdown>
            </>
          )
        }
      />

      {/* No gutter. The page below is flush to the rail, the topbar and the right edge, so
          a strip inset by 12px would be the one row that does not line up with anything.
          Each button carries its own px-3, so the first label still stands off the edge. */}
      <div className="border-b border-line bg-surface">
        <div className="flex items-center gap-0.5 overflow-x-auto scroll-x">
          {([
            { value: "overview", label: "Overview", icon: <Icon.Dashboard size={13} {...ICON} /> },
            { value: "conversations", label: "Conversations", icon: <Icon.MessageSquare size={13} {...ICON} />, count: data?.conversations },
            { value: "history", label: "Buyer history", icon: <Icon.History size={13} {...ICON} />, count: data?.history_messages },
            { value: "dialogs", label: "Bots & channels", icon: <Icon.Link size={13} {...ICON} />, count: data ? data.bots + data.groups + data.channels : undefined },
          ] as const).map((entry) => {
            const active = tab === entry.value;
            return (
              <button
                key={entry.value}
                type="button"
                onClick={() => setTab(entry.value)}
                className={cx(
                  "press relative flex h-[38px] shrink-0 items-center gap-1.5 whitespace-nowrap px-3 text-base font-medium",
                  active ? "text-ink" : "text-muted hover:text-ink",
                )}
              >
                <span className={active ? "text-accent" : "text-faint"}>{entry.icon}</span>
                {entry.label}
                {"count" in entry && entry.count ? (
                  <span className={cx("rounded-full px-1.5 text-xs font-semibold tabular-nums", active ? "bg-accent-soft text-accent" : "bg-neutral-soft text-neutral")}>
                    {entry.count}
                  </span>
                ) : null}
                {active && <span className="absolute inset-x-2 -bottom-px h-[2px] rounded-t bg-accent" />}
              </button>
            );
          })}
        </div>
      </div>

      {/* `flush`, and each tab decides its own height.
          Overview is a column of sections that scrolls; the three table tabs are one panel
          filling the window and scrolling inside itself, which is what makes the page feel
          like an application rather than a document — the toolbar, the column headers and
          the pager stay put while only the rows move. */}
      <PageFill flush className={tab === "overview" ? "scroll-area" : undefined}>
        <div className={cx("flex min-h-0 flex-col", tab === "overview" ? undefined : "h-full")}>
          {seller.isLoading && <div className="p-3"><SkeletonText lines={10} /></div>}
          {seller.isError && !(seller.error instanceof ApiError && seller.error.problem.status === 404) && (
            <div className="p-3">
              <ErrorState error={seller.error} onRetry={() => seller.refetch()} />
            </div>
          )}
          {data && tab === "overview" && (
            <OverviewTab
              seller={data}
              onReconnect={() => setReconnecting(true)}
              onSyncNow={() => sync.mutate()}
              syncing={sync.isPending}
              onConversations={(type) => {
                setConvType(type ?? "");
                setTab("conversations");
              }}
              onImportHistory={() => importHistory.mutate()}
              importing={importHistory.isPending}
              onHistory={() => setTab("history")}
            />
          )}
          {data && tab === "conversations" && (
            <ConversationsTab
              phone={phone}
              type={convType}
              onType={setConvType}
              onReconnect={() => setReconnecting(true)}
            />
          )}
          {data && tab === "history" && (
            <HistoryTab
              phone={phone}
              onImport={() => importHistory.mutate()}
              importing={importHistory.isPending}
            />
          )}
          {data && tab === "dialogs" && (
            <Panel
              title="Bots, channels and groups this account can reach"
              hint="Add a bot as a buyer, or attach a channel as one buyer's price feed"
              icon={<Icon.Link size={13} {...ICON} />}
              fill
              className={FLUSH}
            >
              {/* `source="stored"` — the same chats the Conversations tab beside this one
                  draws, minus the private ones, with the two actions this screen is for.
                  Opening a tab must not dial Telegram, and `bounded={false}` lets the list
                  use the page instead of scrolling inside a 360px window on a screen that
                  was two thirds empty below it. */}
              <DialogPicker
                phone={phone}
                source="stored"
                bounded={false}
                onReconnect={() => setReconnecting(true)}
              />
            </Panel>
          )}
        </div>
      </PageFill>

      {reconnecting && <ConnectAccountModal initialPhone={phone} onClose={() => setReconnecting(false)} />}
      {editing && data && <EditSellerModal seller={data} onClose={() => setEditing(false)} />}
      {disconnecting && data && (
        <ConfirmDialog
          title="Disconnect this account?"
          tone="danger"
          icon={<Icon.Phone size={16} {...ICON} />}
          body={
            <>
              {name} will no longer read prices or send offers.
              <span className="mt-2 block text-muted">
                The Telegram session is <strong className="font-semibold text-ink">not</strong> signed out.
              </span>
            </>
          }
          confirmLabel="Disconnect"
          cancelLabel="Keep it"
          loading={disconnect.isPending}
          onConfirm={() => disconnect.mutate()}
          onCancel={() => setDisconnecting(false)}
        />
      )}
      {deleting && data && (
        <ConfirmDialog
          title="Delete this account?"
          tone="danger"
          icon={<Icon.Delete size={16} {...ICON} />}
          body={
            <>
              {name} will be removed from this app together with everything recorded through it:
              its {data.conversations.toLocaleString()} scanned conversations, the{" "}
              {data.history_messages.toLocaleString()} buyer messages on record, its buyer books and
              its sync history. Sales it took part in stay.
              <span className="mt-2 block text-muted">
                The Telegram account itself is untouched — nothing is signed out. Its local session
                file is moved to <span className="font-mono">data/quarantine</span>, not destroyed.
                You can connect the number again at any time.
              </span>
            </>
          }
          confirmLabel="Delete account"
          cancelLabel="Keep it"
          loading={remove.isPending}
          onConfirm={() => remove.mutate()}
          onCancel={() => setDeleting(false)}
        />
      )}
    </Page>
  );
}

/* ================================================================ overview */

function OverviewTab({
  seller,
  onReconnect,
  onSyncNow,
  syncing,
  onConversations,
  onImportHistory,
  importing,
  onHistory,
}: {
  seller: SellerRow;
  onReconnect: () => void;
  onSyncNow: () => void;
  syncing: boolean;
  /** Open the Conversations tab, optionally on one kind of chat. */
  onConversations: (type?: string) => void;
  onImportHistory: () => void;
  importing: boolean;
  onHistory: () => void;
}) {
  return (
    // No gaps: the sections divide themselves with a hairline and run the full width, which
    // is what a desktop application looks like. Floating cards on a coloured background is a
    // web page, and the 12px of app colour between each card and the rail was the only thing
    // separating this page from the window it lives in.
    <div className="flex flex-col">
      <Panel bodyClassName="p-4" className={SECTION}>
        <div className="flex flex-wrap items-center gap-4">
          <SellerAvatar seller={seller} size={64} />
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <p className="truncate text-lg font-semibold text-ink">{seller.label || seller.phone_masked}</p>
              <Pill size="sm" kind="plain" dot tone={STATE_TONE[seller.state] ?? "neutral"} value={seller.state.replace(/_/g, " ")} />
            </div>
            <p className="mt-0.5 text-base text-muted">
              {seller.username ? `@${seller.username}` : "no username"}
              <span className="font-mono text-faint"> · {seller.phone_masked}</span>
              {seller.telegram_user_id ? <span className="font-mono text-faint"> · id {seller.telegram_user_id}</span> : null}
            </p>
            <p className="mt-1.5 flex flex-wrap items-center gap-2 text-sm text-muted">
              <span className="inline-flex items-center gap-1 rounded-full bg-sunken px-2 py-0.5 font-medium ring-1 ring-line">
                <Icon.Prices size={10} {...ICON} />
                {ROLE_LABEL[seller.role] ?? seller.role}
              </span>
              {seller.created_at && (
                <span>
                  Connected <RelativeTime value={seller.created_at} />
                </span>
              )}
            </p>
          </div>
          {seller.state === "needs_reconnect" && (
            <Button variant="primary" onClick={onReconnect}>
              <Icon.Refresh size={12} {...ICON} />
              Reconnect
            </Button>
          )}
        </div>
      </Panel>

      <ChatBreakdown seller={seller} onOpen={onConversations} />

      <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,360px)_minmax(0,1fr)]">
        <Panel
          title="Health"
          icon={<Icon.Verify size={13} {...ICON} />}
          // `border-x-0` zeroes the width, not the colour, so restoring the right edge at
          // `lg` needs no colour utility — `.panel`'s own `1px solid var(--c-line)` is
          // still there underneath.
          className={cx(SECTION, "lg:border-r")}
        >
          <Row label="Status">
            <span className="flex items-center gap-1.5">
              <Pill size="sm" kind="plain" dot tone={STATE_TONE[seller.state] ?? "neutral"} value={seller.state.replace(/_/g, " ")} />
              <span className="text-muted">{seller.state_detail}</span>
            </span>
          </Row>
          <Row label="Last checked">{seller.last_check_at ? <RelativeTime value={seller.last_check_at} /> : "never"}</Row>
          <Row label="Next check">{seller.state === "connected" && seller.next_sync_at ? <RelativeTime value={seller.next_sync_at} /> : "—"}</Row>
          {/* How many chats, not how many messages inside them.
              This read **47,928** — of which 24,012 were one university department
              supergroup and 15,304 an archived bus group, neither of which this account
              exists to read. *41 chats* is the same truth at a size a person can hold, with
              the total behind it for anyone who wants it. */}
          <Row label="Unread">
            {seller.dialogs.unread_chats ? (
              <Tooltip tip={`${(seller.dialogs.unread ?? 0).toLocaleString()} messages in total`} focusable>
                <span>
                  {seller.dialogs.unread_chats.toLocaleString()}{" "}
                  {seller.dialogs.unread_chats === 1 ? "chat" : "chats"}
                </span>
              </Tooltip>
            ) : (
              <span className="text-faint">none</span>
            )}
          </Row>
          <Row label="Archived">{seller.dialogs.archived || <span className="text-faint">none</span>}</Row>
          {seller.last_error && (
            <Callout tone={seller.state === "needs_reconnect" ? "warn" : "bad"} compact className="mt-2">
              {seller.last_error}
            </Callout>
          )}
        </Panel>

        <BuyersPanel
          seller={seller}
          onConversations={onConversations}
          onImportHistory={onImportHistory}
          importing={importing}
          onHistory={onHistory}
        />
      </div>

      <SyncHistoryPanel phone={seller.phone} onSyncNow={onSyncNow} syncing={syncing} />
    </div>
  );
}

/* ---------------------------------------------------------------- the chat breakdown */

/** What this account's chat list is made of, and a way into each part of it.
 *
 *  Four full-height `Stat` tiles said *Chats · Bots · Groups · Channels* in numbers 28px
 *  tall, cost a whole row of the screen, restated the account card on the page before it,
 *  and led nowhere — the Conversations tab already draws the same figures over a table you
 *  can act on. This is the same facts at a size that matches what they are worth, plus the
 *  *People* count that was missing, and each one opens that table filtered to itself.
 */
function ChatBreakdown({ seller, onOpen }: { seller: SellerRow; onOpen: (type?: string) => void }) {
  const d = seller.dialogs ?? {};
  const facts: { label: string; value: number; type?: string; icon: ReactNode }[] = [
    { label: "Chats", value: seller.conversations || d.total || 0, icon: <Icon.MessageSquare size={12} {...ICON} /> },
    { label: "People", value: d.private ?? 0, type: "person", icon: <Icon.Users size={12} {...ICON} /> },
    { label: "Bots", value: d.bots ?? 0, type: "bot", icon: <Icon.Buyers size={12} {...ICON} /> },
    { label: "Groups", value: d.groups ?? 0, type: "group", icon: <Icon.Users size={12} {...ICON} /> },
    { label: "Channels", value: d.channels ?? 0, type: "channel", icon: <Icon.Megaphone size={12} {...ICON} /> },
  ];
  const nothing = facts.every((fact) => !fact.value);

  return (
    <div className="panel overflow-hidden rounded-none border-x-0 border-t-0 shadow-none">
      <div className="grid grid-cols-2 gap-px bg-line sm:grid-cols-3 lg:grid-cols-5">
        {facts.map((fact) => (
          <Tooltip tip={fact.type ? `Open the Conversations tab, showing only ${fact.label.toLowerCase()}` : "Open the Conversations tab"} key={fact.label}>
            <button
              type="button"
              onClick={() => onOpen(fact.type)}
              className="press group flex items-center gap-2.5 bg-surface px-3.5 py-2.5 text-left transition-colors hover:bg-sunken"
            >
              <span className="text-faint transition-colors group-hover:text-accent">{fact.icon}</span>
              <span className="min-w-0">
                <span className="block font-mono text-lg font-semibold leading-none tabular-nums text-ink">
                  {fact.value.toLocaleString()}
                </span>
                <span className="mt-1 block text-xs font-medium uppercase tracking-wide text-faint">
                  {fact.label}
                </span>
              </span>
            </button>
          </Tooltip>
        ))}
      </div>
      {nothing && (
        <p className="border-t border-line bg-surface px-3.5 py-2 text-sm text-muted">
          This account's chats have not been read yet. The list re-reads itself every hour — or
          press <strong className="font-medium text-ink">Rescan</strong> on the Conversations tab.
        </p>
      )}
    </div>
  );
}

/* --------------------------------------------------------------------- the buyers panel */

/** Every buyer this account reaches, and what it has on record with each of them.
 *
 *  Two panels used to say this. *Buyers it reaches* listed the four buyers with their country
 *  counts; *Buyer history on record*, a screen below, listed the same four buyers with their
 *  message counts and the price channels underneath. Either one alone answers half of "is
 *  this account earning through this buyer", so the operator read both and joined them by
 *  eye. One row per buyer carries all of it.
 */
function BuyersPanel({
  seller,
  onConversations,
  onImportHistory,
  importing,
  onHistory,
}: {
  seller: SellerRow;
  onConversations: (type?: string) => void;
  onImportHistory: () => void;
  importing: boolean;
  onHistory: () => void;
}) {
  const buyers = useQuery({ queryKey: ["buyers", false], queryFn: () => api.buyers() });
  const history = useQuery({
    queryKey: ["seller-history", seller.phone],
    queryFn: () => api.sellerHistory(seller.phone),
    refetchInterval: 15_000,
  });

  // Reached is the *observed* join the Buyers page draws, filtered to this account — never an
  // assumption. The record is what those chats have actually said.
  const reached = (buyers.data ?? []).filter((buyer) =>
    buyer.sources.some((source) => source.phone === seller.phone),
  );
  const feedsOf = new Map(seller.buyers_reached.map((buyer) => [buyer.key, buyer.price_feeds]));
  const recordOf = new Map((history.data?.buyers ?? []).map((row) => [row.key, row]));
  const channels = history.data?.channels ?? [];

  // A buyer with a record but no proven route still belongs on the list: the route is proved
  // by a scan, and a record is proof enough that the two have spoken.
  const extra = (history.data?.buyers ?? []).filter(
    (row) => !reached.some((buyer) => buyer.key === row.key),
  );
  const empty = reached.length === 0 && extra.length === 0 && channels.length === 0;
  const loading = buyers.isLoading || history.isLoading;
  const nothingOnRecord = !history.data || history.data.messages === 0;

  return (
    <Panel
      title="Buyers and price feeds"
      hint={
        history.data && (history.data.messages || history.data.posts)
          ? `${history.data.messages.toLocaleString()} ${history.data.messages === 1 ? "message" : "messages"} · ${history.data.posts.toLocaleString()} ${history.data.posts === 1 ? "post" : "posts"} on record`
          : undefined
      }
      icon={<Icon.Buyers size={13} {...ICON} />}
      className={SECTION}
      busy={buyers.isFetching || history.isFetching}
      bodyClassName={empty ? undefined : "p-0"}
      actions={
        <>
          {!empty && (
            <Button size="sm" variant="ghost" onClick={onHistory}>
              <Icon.OpenExternal size={11} {...ICON} />
              Open the record
            </Button>
          )}
          <Button size="sm" loading={importing} onClick={onImportHistory}>
            <Icon.Refresh size={11} {...ICON} />
            {nothingOnRecord ? `Import ${history.data?.days ?? 90} days` : "Update"}
          </Button>
        </>
      }
      footer={
        history.data && !empty ? (
          <span className="text-xs text-faint">
            {history.data.synced_at ? (
              <>
                Record brought up to date <RelativeTime value={history.data.synced_at} /> · topped up
                every {everyWord(history.data.every_seconds)}
              </>
            ) : (
              "The record has not been read yet"
            )}
          </span>
        ) : undefined
      }
    >
      {loading ? (
        <SkeletonText lines={4} />
      ) : history.isError ? (
        <ErrorState error={history.error} onRetry={() => history.refetch()} />
      ) : empty ? (
        <EmptyState
          title="No buyer found in this account's chats yet"
          hint="Scan its conversations and any buyer bot it talks to appears here, with everything that bot has said on record."
          icon={<Icon.Buyers size={16} {...ICON} />}
          compact
          action={
            <Button size="sm" onClick={() => onConversations("bot")}>
              <Icon.MessageSquare size={11} {...ICON} />
              Look at its bots
            </Button>
          }
        />
      ) : (
        <ul>
          {reached.map((buyer) => (
            <BuyerLine
              key={buyer.key}
              name={buyer.display_name}
              handle={buyer.bot_handle}
              countries={buyer.price_countries}
              feed={(feedsOf.get(buyer.key) ?? 0) > 0}
              active={buyer.active}
              record={recordOf.get(buyer.key)}
              onOpen={onHistory}
            />
          ))}
          {extra.map((row) => (
            <BuyerLine
              key={row.key}
              name={row.display_name}
              handle="on record — no route proved by a scan yet"
              countries={null}
              feed={false}
              active={null}
              record={row}
              onOpen={onHistory}
            />
          ))}
          {channels.map((channel) => (
            <li key={`c${channel.id}`} className="row-hover flex items-center gap-2.5 border-b border-line px-3 py-2 last:border-0">
              <Icon.Megaphone size={14} {...ICON} className="shrink-0 text-faint" />
              <div className="min-w-0 flex-1">
                <p className="truncate text-base font-medium text-ink">{channel.title || channel.buyer_name}</p>
                <p className="truncate text-xs text-faint">
                  prices for {channel.buyer_name} · {channel.posts.toLocaleString()}{" "}
                  {channel.posts === 1 ? "post" : "posts"}
                  {channel.newest_at && (
                    <>
                      {" · last "}
                      <RelativeTime value={channel.newest_at} />
                    </>
                  )}
                </p>
              </div>
              <span className="shrink-0 font-mono text-sm tabular-nums text-muted">
                {channel.prices.toLocaleString()} {channel.prices === 1 ? "price" : "prices"}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

/** One buyer: who it is, what it quotes, and what it has actually done with this account. */
function BuyerLine({
  name,
  handle,
  countries,
  feed,
  active,
  record,
  onOpen,
}: {
  name: string;
  handle: string;
  countries: number | null;
  feed: boolean;
  active: boolean | null;
  record: SellerHistory["buyers"][number] | undefined;
  onOpen: () => void;
}) {
  return (
    <li className="row-hover flex flex-wrap items-center gap-x-2.5 gap-y-1 border-b border-line px-3 py-2 last:border-0">
      <Icon.Buyers size={14} {...ICON} className="shrink-0 text-faint" />
      <div className="min-w-[150px] flex-1">
        <p className="truncate text-base font-medium text-ink">{name}</p>
        <p className="truncate text-xs text-faint">
          {handle}
          {record ? (
            <>
              {" · "}
              <button className="press hover:text-accent hover:underline" onClick={onOpen}>
                {record.messages.toLocaleString()} on record
              </button>
              {record.oldest_at && (
                <>
                  {" since "}
                  <RelativeTime value={record.oldest_at} />
                </>
              )}
            </>
          ) : (
            " · nothing on record yet"
          )}
        </p>
      </div>
      <span className="flex shrink-0 items-center gap-1">
        {record && record.sold > 0 && <Pill size="sm" kind="plain" tone="good" value={`${record.sold} sold`} />}
        {record && record.received > 0 && <Pill size="sm" kind="plain" tone="info" value={`${record.received} received`} />}
        {record && record.rejected > 0 && <Pill size="sm" kind="plain" tone="bad" value={`${record.rejected} refused`} />}
      </span>
      {countries !== null && (
        <span className="shrink-0 font-mono text-sm tabular-nums text-muted">
          {countries > 0 ? `${countries} ${countries === 1 ? "country" : "countries"}` : "no prices yet"}
        </span>
      )}
      {feed && (
        <Pill size="sm" kind="plain" tone="info" value="price feed" title="A price channel of this buyer is read through this account" />
      )}
      {active !== null && (
        <Pill size="sm" kind="plain" dot tone={active ? "good" : "neutral"} value={active ? "active" : "inactive"} />
      )}
    </li>
  );
}

/* ============================================================ buyer history */

const HISTORY_ROWS = 50;

/** A cadence in the operator's words: "5 min", "6 h", "90 s". */
function everyWord(seconds: number): string {
  if (!seconds) return "—";
  if (seconds % 3600 === 0) return `${seconds / 3600} h`;
  if (seconds % 60 === 0) return `${seconds / 60} min`;
  return `${seconds} s`;
}

/** What a message was read as, in the operator's words. The wire names are the parser's
 *  (`rejected`, `code_requested`, `secret_required`); a column that printed those was a column
 *  in a language the operator does not speak. */
const MEANING_LABEL: Record<string, string> = {
  sold: "credited",
  received: "received",
  rejected: "refused",
  frozen: "frozen",
  blocked: "blocked",
  full: "country full",
  duplicate: "duplicate",
  secret_required: "password asked",
  code_requested: "code asked",
  balance: "balance",
};

const KIND_TONE: Record<string, Tone> = {
  sold: "good",
  received: "info",
  rejected: "bad",
  frozen: "bad",
  blocked: "warn",
  full: "warn",
  secret_required: "warn",
  code_requested: "info",
  balance: "neutral",
};

/** Every meaning the parser can write, in the order they matter to a person reading a day's
 *  worth. `full` and `secret_required` had a label and a colour in the two maps above but no
 *  entry here, so 17 of this account's messages could be seen only by scrolling past 2,370
 *  others — the filter could not be asked for them. */
const KIND_OPTIONS = [
  { value: "", label: "Everything" },
  { value: "sold", label: "Credited" },
  { value: "received", label: "Received" },
  { value: "rejected", label: "Refused" },
  { value: "frozen", label: "Frozen" },
  { value: "blocked", label: "Blocked" },
  { value: "full", label: "Country full" },
  { value: "duplicate", label: "Duplicate" },
  { value: "code_requested", label: "Code asked" },
  { value: "secret_required", label: "Password asked" },
  { value: "balance", label: "Balance" },
] as const;

/** The record itself: what the buyers' bots said to this account, and what their price
 *  channels posted — searchable, filterable by buyer, and by what a message meant. */
function HistoryTab({ phone, onImport, importing }: { phone: string; onImport: () => void; importing: boolean }) {
  const [view, setView] = useState<"messages" | "posts">("messages");
  const [buyer, setBuyer] = useState("");
  const [kind, setKind] = useState("");
  const [q, setQ] = useState("");
  const [needle, setNeedle] = useState("");
  const [page, setPage] = useState(1);
  useEffect(() => {
    const timer = setTimeout(() => {
      setNeedle(q.trim());
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [q]);

  // The live feed invalidates these the moment the record moves (`record.updated`, D63);
  // the minute timer is the fallback for a browser whose stream is down. Before this the tab
  // never refetched on its own: what it showed was whatever was on record when it opened.
  const summary = useQuery({
    queryKey: ["seller-history", phone],
    queryFn: () => api.sellerHistory(phone),
    refetchInterval: 60_000,
  });
  const messages = useQuery({
    queryKey: ["seller-history-messages", phone, buyer, kind, needle, page],
    queryFn: () =>
      api.sellerHistoryMessages(phone, {
        buyer: buyer || undefined,
        kind: kind || undefined,
        q: needle || undefined,
        page,
        page_size: HISTORY_ROWS,
      }),
    enabled: view === "messages",
    refetchInterval: 60_000,
    placeholderData: (previous) => previous,
  });
  const posts = useQuery({
    queryKey: ["seller-history-posts", phone, buyer, needle, page],
    queryFn: () =>
      api.sellerHistoryPosts(phone, { buyer: buyer || undefined, q: needle || undefined, page, page_size: HISTORY_ROWS }),
    enabled: view === "posts",
    refetchInterval: 60_000,
    placeholderData: (previous) => previous,
  });

  const active = view === "messages" ? messages : posts;
  const total = active.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / HISTORY_ROWS));
  const buyerOptions = summary.data
    ? [...new Map([...summary.data.buyers.map((b) => [b.key, b.display_name] as const), ...summary.data.channels.map((c) => [c.buyer_key, c.buyer_name] as const)]).entries()]
    : [];
  const filtered = !!buyer || !!kind || !!needle;

  return (
    <Panel
      title={view === "messages" ? "Buyer conversations" : "Price channel posts"}
      hint={total ? total.toLocaleString() : undefined}
      icon={<Icon.History size={13} {...ICON} />}
      fill
      className={FLUSH}
      busy={active.isFetching}
      bodyClassName="flex min-h-0 flex-col overflow-hidden p-0"
      actions={
        <Button size="sm" loading={importing} onClick={onImport}>
          <Icon.Refresh size={11} {...ICON} />
          Update
        </Button>
      }
    >
      <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-line px-3 py-2">
        <Segmented
          value={view}
          onChange={(next) => { setView(next); setPage(1); }}
          options={[
            { value: "messages", label: "Messages" },
            { value: "posts", label: "Channel posts" },
          ]}
          size="sm"
        />
        <select
          aria-label="Messages from"
          className="h-[26px] rounded-[6px] border border-line-strong bg-surface px-2 text-sm text-ink"
          value={buyer}
          onChange={(event) => { setBuyer(event.target.value); setPage(1); }}
        >
          <option value="">Every buyer</option>
          {buyerOptions.map(([key, name]) => (
            <option key={key} value={key}>{name}</option>
          ))}
        </select>
        {view === "messages" && (
          <Segmented
            value={kind}
            onChange={(next) => { setKind(next); setPage(1); }}
            options={KIND_OPTIONS.map((o) => ({ value: o.value, label: o.label }))}
            size="sm"
          />
        )}
        <SearchInput value={q} onChange={setQ} placeholder="Search the text" className="w-48" />
        {summary.data && (
          <Tooltip tip="The record is topped up on this clock, and the moment the server reads it this table follows." focusable>
            <span className="ml-auto text-xs text-faint">
              {summary.data.synced_at ? (
                <>
                  Read <RelativeTime value={summary.data.synced_at} /> · every {everyWord(summary.data.every_seconds)}
                </>
              ) : (
                "Not read yet"
              )}
            </span>
          </Tooltip>
        )}
      </div>

      {active.isLoading ? (
        <SkeletonText lines={6} />
      ) : active.isError ? (
        <ErrorState error={active.error} onRetry={() => active.refetch()} />
      ) : total === 0 ? (
        <EmptyState
          title={filtered ? "Nothing matches" : "Nothing on record yet"}
          hint={filtered ? "Clear the search or filters." : `Import the last ${summary.data?.days ?? 90} days to fill this in.`}
          icon={<Icon.History size={16} {...ICON} />}
          compact
          action={
            !filtered ? (
              <Button size="sm" variant="primary" loading={importing} onClick={onImport}>
                <Icon.Refresh size={11} {...ICON} />
                Import
              </Button>
            ) : undefined
          }
        />
      ) : view === "messages" ? (
        <div className="scroll-area min-h-0 flex-1">
          <table className="w-full border-collapse text-base" style={{ minWidth: 720 }}>
            <thead className="thead sticky top-0">
              <tr>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">When</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Buyer</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Read as</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Message</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-right font-semibold">Price</th>
              </tr>
            </thead>
            <tbody>
              {(messages.data?.items ?? []).map((row) => (
                <MessageRow key={row.id} row={row} />
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="scroll-area min-h-0 flex-1">
          <table className="w-full border-collapse text-base" style={{ minWidth: 720 }}>
            <thead className="thead sticky top-0">
              <tr>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Posted</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Channel</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Prices</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Post</th>
              </tr>
            </thead>
            <tbody>
              {(posts.data?.items ?? []).map((row) => (
                <PostRow key={row.id} row={row} />
              ))}
            </tbody>
          </table>
        </div>
      )}

      {total > HISTORY_ROWS && (
        <div className="shrink-0 border-t border-line px-3 py-2">
          <Pagination page={page} pages={pages} total={total} onPage={setPage} pageSize={HISTORY_ROWS} unit={view === "messages" ? "message" : "post"} />
        </div>
      )}
    </Panel>
  );
}

function MessageRow({ row }: { row: BuyerMessageRow }) {
  const kind = row.event_kind;
  return (
    <tr className="row-hover border-b border-line align-top">
      <td className="whitespace-nowrap px-3 py-2 text-muted"><RelativeTime value={row.sent_at} /></td>
      <td className="whitespace-nowrap px-3 py-2 text-ink">
        {row.outgoing ? <span className="text-faint">you → </span> : null}
        {row.buyer_name}
      </td>
      <td className="whitespace-nowrap px-3 py-2">
        {kind ? (
          <Pill size="sm" kind="plain" tone={KIND_TONE[kind] ?? "neutral"} value={MEANING_LABEL[kind] ?? kind.replace(/_/g, " ")} />
        ) : (
          <span className="text-faint">—</span>
        )}
      </td>
      <td className="px-3 py-2">
        {/* Folded to six lines, and opened by clicking it.
            A two-line clamp cut a balance reply at "Account ID", which is the half that says
            nothing — so the clamp came off entirely, and one reply then filled the screen.
            Both are the same mistake from opposite ends: the column has to show enough of a
            long message to recognise it, and still let the eye reach the next row. Six lines
            clears every balance header this app has seen; anything longer says so and opens
            in place. */}
        <MessageText text={row.text} />
        {row.event_phone && (
          // The number a message is about is a row in Inventory; the link opens it there.
          <Tooltip tip="Open this number in Inventory">
            <Link
              to={`/inventory?q=${encodeURIComponent(row.event_phone)}`}
              className="mt-0.5 block font-mono text-xs text-faint hover:text-accent"
            >
              +{row.event_phone}
            </Link>
          </Tooltip>
        )}
      </td>
      <td className="whitespace-nowrap px-3 py-2 text-right font-mono tabular-nums text-muted">
        {row.price_cents !== null ? money(row.price_cents) : <span className="text-faint">—</span>}
      </td>
    </tr>
  );
}

/** A message body that folds. Six lines by default, the whole thing on a click — and the
 *  cursor and the hint only appear when there is in fact something folded away. */
function MessageText({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const long = text.split("\n").length > 6 || text.length > 420;
  if (!long) return <span className="whitespace-pre-wrap break-words text-ink">{text}</span>;
  return (
    <Tooltip tip={open ? "Fold this message" : "Show the whole message"}>
      <button
        type="button"
        className="press block w-full text-left"
        onClick={() => setOpen((was) => !was)}
      >
        <span className={cx("block whitespace-pre-wrap break-words text-ink", !open && "line-clamp-6")}>
          {text}
        </span>
        <span className="mt-0.5 inline-flex items-center gap-1 text-xs font-medium text-faint hover:text-accent">
          <Icon.ChevronDown size={10} {...ICON} className={open ? "rotate-180" : undefined} />
          {open ? "Show less" : "Show the whole message"}
        </span>
      </button>
    </Tooltip>
  );
}

function PostRow({ row }: { row: BuyerChannelPostRow }) {
  return (
    <tr className="row-hover border-b border-line align-top">
      <td className="whitespace-nowrap px-3 py-2 text-muted"><RelativeTime value={row.posted_at} /></td>
      <td className="px-3 py-2">
        <Tooltip tip={row.channel_title}><span className="block truncate text-ink" style={{ maxWidth: 220 }}>{row.channel_title || row.buyer_name}</span></Tooltip>
        <span className="block truncate text-xs text-faint">{row.buyer_name}</span>
      </td>
      <td className="px-3 py-2">
        {row.quotes.length ? (
          <span className="flex flex-wrap gap-1">
            {row.quotes.map((quote, index) => (
              <span key={`${quote.country_iso}-${index}`} className="inline-flex items-center gap-1 rounded-full bg-sunken px-1.5 py-0.5 text-xs font-medium tabular-nums text-ink ring-1 ring-line">
                {quote.country_iso.toUpperCase()} {money(quote.price_cents)}
                {quote.capacity === "full" ? <span className="text-warn">full</span> : null}
              </span>
            ))}
          </span>
        ) : (
          <span className="text-faint">—</span>
        )}
      </td>
      <td className="px-3 py-2">
        <Tooltip tip={row.text} whenClipped><span className="line-clamp-2 whitespace-pre-wrap break-words text-muted">{row.text}</span></Tooltip>
      </td>
    </tr>
  );
}

/* ============================================================ conversations */

/** *Groups* covers supergroups too. Telegram's split between the two is its own history,
 *  not something an operator scanning a chat list cares about, and every count beside this
 *  filter — the breakdown on Overview, the picker's *Group* tab — has always added them
 *  together. A separate *Supergroups* chip meant clicking *Groups 38* showed 13. */
const TYPE_OPTIONS = [
  { value: "", label: "All" },
  { value: "person", label: "People" },
  { value: "bot", label: "Bots" },
  { value: "group", label: "Groups" },
  { value: "channel", label: "Channels" },
] as const;

const PAGE_SIZE = 50;

function ConversationsTab({
  phone,
  type,
  onType,
  onReconnect,
}: {
  phone: string;
  type: string;
  onType: (next: string) => void;
  onReconnect: () => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const setType = (next: string) => {
    onType(next);
    setPage(1);
  };
  // Arriving from the breakdown with a filter already set must not leave the pager on a page
  // that filter does not have.
  useEffect(() => setPage(1), [type]);
  const [open, setOpen] = useState<AccountConversation | null>(null);

  const scan = useQuery({
    queryKey: ["seller-scan", phone],
    queryFn: async () => {
      try {
        return await api.sellerConversationScan(phone);
      } catch (error) {
        if (error instanceof ApiError && error.problem.status === 404) return null;
        throw error;
      }
    },
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "pending" || status === "running" ? 1500 : false;
    },
  });
  const running = scan.data?.status === "pending" || scan.data?.status === "running";

  // The moment a scan settles, the table and the tab count are stale.
  useEffect(() => {
    if (running) return;
    queryClient.invalidateQueries({ queryKey: ["seller-conversations", phone] });
    queryClient.invalidateQueries({ queryKey: ["seller", phone] });
  }, [running, phone, queryClient]);

  const conversations = useQuery({
    queryKey: ["seller-conversations", phone, q, type, page],
    queryFn: () => api.sellerConversations(phone, { q: q || undefined, type: type || undefined, page, page_size: PAGE_SIZE }),
  });

  const rescan = useMutation({
    mutationFn: () => (scan.data ? api.rescanSellerConversations(phone, true) : api.startSellerConversationScan(phone, true)),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["seller-scan", phone] }),
    onError: (error) => toast.error("Could not scan", problemOf(error)?.detail),
  });

  const rows = conversations.data?.items ?? [];
  const total = conversations.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const filtered = !!q || !!type;

  return (
    <>
      <Panel
        title="Conversations"
        hint={total ? total.toLocaleString() : undefined}
        icon={<Icon.MessageSquare size={13} {...ICON} />}
        fill
        className={FLUSH}
        busy={conversations.isFetching || running}
        // A flex column that does not scroll itself: the toolbar and the pager stay put and
        // only the rows move, which is the difference between an application and a document.
        bodyClassName="flex min-h-0 flex-col overflow-hidden p-0"
        actions={
          <Button size="sm" loading={rescan.isPending || running} disabled={running} onClick={() => rescan.mutate()}>
            <Icon.Refresh size={11} {...ICON} />
            {running ? "Scanning" : "Rescan"}
          </Button>
        }
      >
        <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-line px-3 py-2">
          <SearchInput
            value={q}
            onChange={(next) => { setQ(next); setPage(1); }}
            placeholder="Find a chat"
            className="w-56"
          />
          <Segmented value={type} onChange={setType} options={TYPE_OPTIONS.map((o) => ({ value: o.value, label: o.label }))} size="sm" />
          <span className="ml-auto flex items-center gap-2">
            {scan.data?.finished_at && !running && (
              <Tooltip tip="The chat list is re-read every hour on its own; Rescan reads it now." focusable>
                <span className="text-xs text-faint">
                  Scanned <RelativeTime value={scan.data.finished_at} /> · hourly
                </span>
              </Tooltip>
            )}
            {(rows.length > 0 || (scan.data?.total_conversations ?? 0) > 0) && (
              <ExportMenu phone={phone} total={scan.data?.total_conversations ?? total} />
            )}
          </span>
        </div>

        {scan.data?.error && (
          <Callout tone="bad" compact className="m-3">
            {scan.data.error}
          </Callout>
        )}

        {conversations.isLoading ? (
          <SkeletonText lines={6} />
        ) : conversations.isError ? (
          <ErrorState error={conversations.error} onRetry={() => conversations.refetch()} />
        ) : rows.length === 0 ? (
          <EmptyState
            title={filtered ? "No chat matches" : running ? "Reading this account's chats" : "No conversations yet"}
            hint={filtered ? "Clear the search or filter." : running ? undefined : "Rescan to read this account's chats."}
            icon={<Icon.MessageSquare size={16} {...ICON} />}
            compact
            action={
              !filtered && !running ? (
                <Button size="sm" variant="primary" loading={rescan.isPending} onClick={() => rescan.mutate()}>
                  <Icon.Refresh size={11} {...ICON} />
                  Rescan
                </Button>
              ) : undefined
            }
          />
        ) : (
          <div className="scroll-area min-h-0 flex-1">
            <table className="w-full border-collapse text-base" style={{ minWidth: 680 }}>
              <thead className="thead sticky top-0">
                <tr>
                  <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Chat</th>
                  <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Type</th>
                  <th className="border-b border-line bg-surface px-3 py-2 text-right font-semibold">Members</th>
                  <th className="border-b border-line bg-surface px-3 py-2 text-right font-semibold">Unread</th>
                  <th className="border-b border-line bg-surface px-3 py-2 text-right font-semibold">Last message</th>
                  <th className="border-b border-line bg-surface px-2 py-2" aria-label="Flags" />
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <ConversationRow key={row.id} row={row} onOpen={() => setOpen(row)} />
                ))}
              </tbody>
            </table>
          </div>
        )}

        {total > PAGE_SIZE && (
          <div className="shrink-0 border-t border-line px-3 py-2">
            <Pagination page={page} pages={pages} total={total} onPage={setPage} pageSize={PAGE_SIZE} unit="conversation" />
          </div>
        )}
      </Panel>

      {open && (
        <ConversationDrawer
          phone={phone}
          conversation={open}
          onClose={() => setOpen(null)}
          onReconnect={() => { setOpen(null); onReconnect(); }}
        />
      )}
    </>
  );
}

/** Every conversation of the latest scan as a file — the whole account, not the page or the
 *  filter on screen. Three shapes because three readers: a workbook for a person in Excel (a
 *  sheet per kind, names in any script, dates as dates, links clickable), CSV for whatever
 *  else eats a spreadsheet, JSON for a program. The browser saves the file itself; nothing
 *  here reads Telegram, and nothing in the file is a message. */
function ExportMenu({ phone, total }: { phone: string; total: number }) {
  return (
    <Dropdown
      width={264}
      trigger={({ toggle }) => (
        <Button size="sm" variant="ghost" onClick={toggle} title="Download every conversation of this account">
          <Icon.Export size={12} {...ICON} />
          Export
          <Icon.ChevronDown size={11} {...ICON} />
        </Button>
      )}
    >
      {(close) => (
        <div className="py-1">
          <p className="px-3 pb-1.5 pt-1 text-xs leading-snug text-faint">
            All {total.toLocaleString()} conversations of the latest scan — names, ids, usernames,
            flags and counts. Never messages.
          </p>
          <MenuItem
            icon={<Icon.Export size={13} {...ICON} />}
            right={<span className="font-mono text-xs text-faint">.xlsx</span>}
            onClick={() => { close(); downloadFile(api.sellerConversationsExportUrl(phone, "xlsx")); }}
          >
            Excel workbook — a sheet per kind
          </MenuItem>
          <MenuItem
            icon={<Icon.Columns size={13} {...ICON} />}
            right={<span className="font-mono text-xs text-faint">.csv</span>}
            onClick={() => { close(); downloadFile(api.sellerConversationsExportUrl(phone, "csv")); }}
          >
            CSV — for another spreadsheet
          </MenuItem>
          <MenuItem
            icon={<Icon.Document size={13} {...ICON} />}
            right={<span className="font-mono text-xs text-faint">.json</span>}
            onClick={() => { close(); downloadFile(api.sellerConversationsExportUrl(phone, "json")); }}
          >
            JSON — for a program
          </MenuItem>
        </div>
      )}
    </Dropdown>
  );
}

function ConversationRow({ row, onOpen }: { row: AccountConversation; onOpen: () => void }) {
  const icon =
    row.conversation_type === "bot" ? <Icon.Buyers size={14} {...ICON} /> :
    row.conversation_type === "channel" ? <Icon.Megaphone size={14} {...ICON} /> :
    row.conversation_type === "person" ? <Icon.Users size={14} {...ICON} /> :
    <Icon.MessageSquare size={14} {...ICON} />;
  const sized = row.conversation_type !== "person" && row.conversation_type !== "bot";
  return (
    <tr
      className="row-hover cursor-pointer border-b border-line"
      tabIndex={0}
      onClick={onOpen}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onOpen();
        }
      }}
    >
      <td className="px-3 py-2">
        <span className="flex min-w-0 items-center gap-2.5">
          <span className="shrink-0 text-faint">{icon}</span>
          <span className="min-w-0">
            <span className="block truncate font-medium text-ink">
              {row.title || (row.username ? `@${row.username}` : "—")}
            </span>
            {row.username && row.title && (
              <span className="block truncate text-xs text-faint">@{row.username}</span>
            )}
          </span>
        </span>
      </td>
      <td className="px-3 py-2">
        <Pill size="sm" kind="plain" value={row.conversation_type} />
      </td>
      <td className="px-3 py-2 text-right font-mono tabular-nums text-muted">
        {/* `0 members` is not a fact about a group — it is Telegram declining to say, which
            arrives as 0 as often as it arrives as null. Both read as "not known". */}
        {sized && row.member_count ? row.member_count.toLocaleString() : <span className="text-faint">—</span>}
      </td>
      <td className="px-3 py-2 text-right font-mono tabular-nums">
        {row.unread_count ? (
          <span className="inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-accent px-1.5 text-xs font-semibold text-accent-ink">
            {row.unread_count > 999 ? "999+" : row.unread_count}
          </span>
        ) : (
          <span className="text-faint">—</span>
        )}
      </td>
      <td className="px-3 py-2 text-right text-muted">
        {row.last_activity_at ? <RelativeTime value={row.last_activity_at} /> : <span className="text-faint">—</span>}
      </td>
      <td className="px-2 py-2">
        <span className="flex items-center justify-end gap-1 text-faint">
          {row.is_pinned && <Icon.Pin size={12} {...ICON} aria-label="Pinned" />}
          {row.is_archived && <Icon.Archive size={12} {...ICON} aria-label="Archived" />}
        </span>
      </td>
    </tr>
  );
}

/* ============================================================ sync history */

const HISTORY_PAGE = 10;

/** The price cron runs every minute and books its run against whichever account it read
 *  through, so it drowns this panel: 122 of one account's 160 runs, ten to a page, put the
 *  two health checks and four scans that are actually *about the account* thirteen pages
 *  down. They are still one click away — they are just not the default reading. */
const CRON_KINDS = "price_sync";

function SyncHistoryPanel({ phone, onSyncNow, syncing }: { phone: string; onSyncNow: () => void; syncing: boolean }) {
  const [page, setPage] = useState(1);
  const [scope, setScope] = useState<"account" | "all">("account");
  const runs = useQuery({
    queryKey: ["seller-sync-runs", phone, scope, page],
    queryFn: () =>
      api.sellerSyncRuns(phone, {
        exclude: scope === "account" ? CRON_KINDS : undefined,
        page,
        page_size: HISTORY_PAGE,
      }),
    // The stream says when a sync finishes (`sync.finished`, D63); the timer is the fallback.
    refetchInterval: 20_000,
    placeholderData: (previous) => previous,
  });
  const rows = runs.data?.items ?? [];
  const total = runs.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / HISTORY_PAGE));

  return (
    <Panel
      title="Sync history"
      hint={total ? `${total} ${total === 1 ? "run" : "runs"}` : undefined}
      icon={<Icon.History size={13} {...ICON} />}
      className="rounded-none border-0 shadow-none"
      busy={runs.isFetching}
      bodyClassName="p-0"
      actions={
        <>
          <Segmented
            value={scope}
            onChange={(next) => { setScope(next); setPage(1); }}
            options={[
              { value: "account", label: "This account" },
              { value: "all", label: "Everything" },
            ]}
            size="sm"
          />
          <Button size="sm" loading={syncing} onClick={onSyncNow}>
            <Icon.Refresh size={11} {...ICON} />
            Sync now
          </Button>
        </>
      }
    >
      {runs.isLoading ? (
        <SkeletonText lines={4} />
      ) : runs.isError ? (
        <ErrorState error={runs.error} onRetry={() => runs.refetch()} />
      ) : rows.length === 0 ? (
        <EmptyState
          title={scope === "account" ? "No health check or scan yet" : "No syncs yet"}
          hint={scope === "account" ? "Price pulls are hidden here — switch to Everything to see them." : undefined}
          icon={<Icon.History size={16} {...ICON} />}
          compact
        />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-base" style={{ minWidth: 640 }}>
            <thead className="thead sticky top-0">
              <tr>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">What</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">When</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-right font-semibold">Took</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Result</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-right font-semibold">Found / Updated / Failed</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((run) => (
                <SyncRunRow key={run.id} run={run} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {total > HISTORY_PAGE && (
        <div className="border-t border-line px-3 py-2">
          <Pagination page={page} pages={pages} total={total} onPage={setPage} pageSize={HISTORY_PAGE} unit="run" />
        </div>
      )}
    </Panel>
  );
}

const KIND_LABEL: Record<string, string> = {
  seller_health: "Health check",
  price_sync: "Price pull",
  seller_conversations: "Conversation scan",
  buyer_history: "Buyer history",
};

function SyncRunRow({ run }: { run: SyncRun }) {
  const tone: Tone = run.status === "completed" ? "good" : run.status === "failed" ? "bad" : "warn";
  return (
    <tr className="row-hover border-b border-line">
      <td className="px-3 py-2 text-ink">{KIND_LABEL[run.kind] ?? run.kind.replace(/_/g, " ")}</td>
      <td className="px-3 py-2 text-muted"><RelativeTime value={run.started_at} /></td>
      <td className="px-3 py-2 text-right font-mono tabular-nums text-muted">
        {run.duration_ms !== null ? <Age seconds={run.duration_ms / 1000} warnAfter={30} badAfter={120} /> : "—"}
      </td>
      <td className="px-3 py-2">
        <span className="flex items-center gap-1.5">
          <Pill size="sm" kind="plain" dot tone={tone} value={run.status} />
          {run.error && <Tooltip tip={run.error} whenClipped><span className="truncate text-xs text-bad">{run.error}</span></Tooltip>}
        </span>
      </td>
      <td className="px-3 py-2 text-right font-mono tabular-nums text-muted">
        {run.discovered} / <span className="text-good">{run.updated}</span> /{" "}
        <span className={run.failed ? "text-bad" : ""}>{run.failed}</span>
      </td>
    </tr>
  );
}
