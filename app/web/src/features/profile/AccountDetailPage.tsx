/**
 * One connected account, in full: who it is, how it is doing, what it holds and what it
 * reaches — and every conversation it can open, readable in place.
 *
 * Enhanced with:
 * - Telegram Android chat integration with instant launcher from buyers, history, and header
 * - Real-time auto-refresh ticker for SMS, buyer replies, and pricing channels
 * - Authentic Telegram Android Chat List view mode with avatars, badges, and unread pills
 * - One-click buyer bot direct chat workflows from Overview, History, and Dialogs
 * - Live presence, proxy metrics, and health indicators
 */

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";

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
  MenuLabel,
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
  Tabs,
  cx,
  downloadFile,
  money,
  problemOf,
  selectSmClass,
  useTicker,
} from "../../components/ui";
import type { Tone } from "../../components/ui";
import { Pagination } from "../../components/table";
import { ConnectAccountModal, DialogPicker, FirstSyncLine } from "./ConnectAccount";
import { ConversationDrawer } from "./ConversationDrawer";
import { EditSellerModal } from "./ProfilePage";
import { Tooltip } from "../../components/tooltip";

type Tab = "overview" | "conversations" | "history" | "dialogs";

const TAB_PATH: Record<Tab, string> = {
  overview: "",
  conversations: "conversations",
  history: "buyer-history",
  dialogs: "bots-and-channels",
};
const TAB_OF_PATH = Object.fromEntries(
  Object.entries(TAB_PATH).map(([tab, path]) => [path, tab as Tab]),
) as Record<string, Tab>;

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

// Telegram Android signature avatar gradient colors
export function AccountDetailPage() {
  const [autoRefreshSec, setAutoRefreshSec] = useState<number>(10);
  useTicker(autoRefreshSec > 0 ? autoRefreshSec * 1000 : 30_000);

  const { phone = "" } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const toast = useToast();

  const { tab: tabPath = "" } = useParams();
  const tab: Tab = TAB_OF_PATH[tabPath] ?? "overview";
  const setTab = (next: Tab) =>
    navigate(`/profile/${encodeURIComponent(phone)}${TAB_PATH[next] ? `/${TAB_PATH[next]}` : ""}`);

  const [convType, setConvType] = useState("");
  const [reconnecting, setReconnecting] = useState(false);
  const [editing, setEditing] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [deleting, setDeleting] = useState(false);

  // Elevated conversation drawer state: can be opened from ANY section or tab!
  const [openConv, setOpenConv] = useState<AccountConversation | null>(null);

  const seller = useQuery({
    queryKey: ["seller", phone],
    queryFn: () => api.seller(phone),
    retry: (count, error) => !(error instanceof ApiError && error.problem.status === 404) && count < 2,
    refetchInterval: autoRefreshSec > 0 ? autoRefreshSec * 1000 : false,
  });
  const data = seller.data;

  // Buyers query for quick launcher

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
        "Its records are gone from this app; Telegram was not signed out",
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
        "Reading buyer history",
        "Reading what the buyers said to this account — 90 days the first time, only what is new after.",
      );
    },
    onError: (error) => toast.error("Could not read the buyer history", problemOf(error)?.detail),
  });

  // Direct helper to launch Telegram Android drawer for ANY bot handle or channel
  const openChatByHandle = async (handle: string, fallbackTitle?: string) => {
    const clean = handle.replace(/^@/, "").trim().toLowerCase();
    try {
      const res = await api.sellerConversations(phone, { q: clean, page_size: 10 });
      const match =
        res.items.find(
          (c) =>
            (c.username && c.username.toLowerCase() === clean) ||
            (c.title && c.title.toLowerCase().includes(clean)),
        ) || res.items[0];
      if (match) {
        setOpenConv(match);
        return;
      }
    } catch (error) {
      toast.error("Could not look the chat up", problemOf(error)?.detail);
      return;
    }
    // The server reads a chat only through a row the conversation scan wrote, so a drawer
    // opened on an invented id could only ever answer 404. Say what to do instead.
    toast.error(
      `${fallbackTitle || handle} is not in this account's conversation list yet`,
      "Run a conversation rescan from the Conversations tab, or open the chat in Telegram once so the next scan finds it.",
    );
  };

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
                Back to Connects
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
        title={
          <span className="flex min-w-0 items-center gap-2">
            <Button variant="link" size="sm" onClick={() => navigate("/profile")}>
              <Icon.ChevronLeft {...ICON} />
              Connects
            </Button>
            <span aria-hidden="true" className="text-faint">/</span>
            <h1 className="truncate text-md font-semibold text-ink">{name}</h1>
            {data && (
              <Pill size="sm" kind="plain" dot tone={STATE_TONE[data.state] ?? "neutral"} value={data.state.replace(/_/g, " ")} />
            )}
          </span>
        }
        lead={
          data && (
            <span className="hidden min-w-0 truncate text-sm text-muted xl:inline">
              {[
                `+${phone}`,
                data.username ? `@${data.username}` : "",
                data.telegram_user_id ? `id ${data.telegram_user_id}` : "",
                ROLE_LABEL[data.role] ?? data.role,
              ]
                .filter(Boolean)
                .join(" · ")}
            </span>
          )
        }
        actions={
          data && (
            <>
              <Tooltip tip="Balance the buyers credited to this account">
                <span className="mr-1 font-mono text-base text-good">{money(data.total_balance_cents ?? 0)}</span>
              </Tooltip>
              {needsReconnect ? (
                <Button variant="primary" onClick={() => setReconnecting(true)}>
                  <Icon.Refresh {...ICON} />
                  Reconnect
                </Button>
              ) : (
                <Button
                  loading={sync.isPending}
                  disabled={data.state === "cooldown"}
                  onClick={() => sync.mutate()}
                  title="Check the session and refresh its chats"
                >
                  <Icon.Refresh {...ICON} />
                  Sync
                </Button>
              )}
              <Dropdown
                width={230}
                trigger={({ open, toggle }) => (
                  <IconButton label="More" active={open} onClick={toggle}>
                    <Icon.More {...ICON} />
                  </IconButton>
                )}
              >
                {(close) => (
                  <div className="py-1">
                    <MenuItem icon={<Icon.Guide {...ICON} />} onClick={() => { close(); setEditing(true); }}>
                      Rename or set role
                    </MenuItem>
                    <MenuItem
                      icon={data.active ? <Icon.Clock {...ICON} /> : <Icon.Play {...ICON} />}
                      disabled={!data.authorized || pause.isPending}
                      onClick={() => { close(); pause.mutate(!data.active); }}
                    >
                      {data.active ? "Pause selling" : "Resume selling"}
                    </MenuItem>
                    <MenuItem
                      icon={<Icon.Copy {...ICON} />}
                      onClick={() => {
                        close();
                        navigator.clipboard?.writeText(data.phone).catch(() => undefined);
                        toast.success("Copied the number");
                      }}
                    >
                      Copy phone number
                    </MenuItem>
                    <MenuDivider />
                    <MenuLabel>Refresh this page</MenuLabel>
                    {[0, 5, 10, 30].map((seconds) => (
                      <MenuItem
                        key={seconds}
                        checked={autoRefreshSec === seconds}
                        right={autoRefreshSec === seconds ? <Icon.Check {...ICON} /> : undefined}
                        onClick={() => { setAutoRefreshSec(seconds); close(); }}
                      >
                        {seconds ? `Every ${seconds} seconds` : "Off"}
                      </MenuItem>
                    ))}
                    <MenuDivider />
                    <MenuItem icon={<Icon.Link {...ICON} />} tone="danger" onClick={() => { close(); setDisconnecting(true); }}>
                      Disconnect (keep its record)
                    </MenuItem>
                    <MenuItem icon={<Icon.Delete {...ICON} />} tone="danger" onClick={() => { close(); setDeleting(true); }}>
                      Delete account and records
                    </MenuItem>
                  </div>
                )}
              </Dropdown>
            </>
          )
        }
      />
      {/* A first sync closed while it ran — a reconnect from this page — opens again from here. */}
      <FirstSyncLine phone={phone} name={name} className="shrink-0 border-b border-line bg-surface px-4 py-2" />
      <div className="shrink-0 bg-surface px-2">
        <Tabs
          value={tab}
          onChange={setTab}
          tabs={[
            { value: "overview", label: "Overview" },
            { value: "conversations", label: "Conversations", count: data?.conversations },
            { value: "history", label: "Buyer history", count: data?.history_messages },
            { value: "dialogs", label: "Bots & channels", count: data ? data.bots + data.groups + data.channels : undefined },
          ]}
        />
      </div>

      {/* ================================= Tab Panels ================================= */}
      <PageFill flush className={tab === "overview" ? "scroll-area" : undefined}>
        <div className={cx("flex min-h-0 flex-col", tab === "overview" ? undefined : "h-full")}>
          {seller.isLoading && (
            <div className="p-4">
              <SkeletonText lines={10} />
            </div>
          )}
          {seller.isError && !(seller.error instanceof ApiError && seller.error.problem.status === 404) && (
            <div className="p-4">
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
              onOpenChat={openChatByHandle}
            />
          )}

          {data && tab === "conversations" && (
            <ConversationsTab
              phone={phone}
              type={convType}
              onType={setConvType}
              onReconnect={() => setReconnecting(true)}
              onOpenConv={(conv) => setOpenConv(conv)}
            />
          )}

          {data && tab === "history" && (
            <HistoryTab
              phone={phone}
              onImport={() => importHistory.mutate()}
              importing={importHistory.isPending}
              autoRefresh={autoRefreshSec > 0}
              onOpenChat={openChatByHandle}
            />
          )}

          {data && tab === "dialogs" && (
            <Panel
              title="Bots, channels and groups this account reaches"
              hint="Add a bot as a buyer or attach a channel as a live price feed"
              icon={<Icon.Link size={13} {...ICON} />}
              fill
              className={FLUSH}
            >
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

      {/* Elevating the Telegram Android Live Drawer globally on the page */}
      {openConv && (
        <ConversationDrawer
          phone={phone}
          conversation={openConv}
          onClose={() => setOpenConv(null)}
          onReconnect={() => {
            setOpenConv(null);
            setReconnecting(true);
          }}
        />
      )}

      {/* Modals & Dialogs */}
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
              {name} will be removed from this app together with its records:
              its {data.conversations.toLocaleString()} scanned conversations, the{" "}
              {data.history_messages.toLocaleString()} buyer messages on record, and its sync history.
              <span className="mt-2 block text-muted">
                The Telegram account itself is untouched — nothing is signed out.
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

/* ============================================================ Overview Tab */

function OverviewTab({
  seller,
  onReconnect,
  onSyncNow,
  syncing,
  onConversations,
  onImportHistory,
  importing,
  onHistory,
  onOpenChat,
}: {
  seller: SellerRow;
  onReconnect: () => void;
  onSyncNow: () => void;
  syncing: boolean;
  onConversations: (type?: string) => void;
  onImportHistory: () => void;
  importing: boolean;
  onHistory: () => void;
  onOpenChat: (handle: string, title?: string) => void;
}) {
  return (
    <div className="flex flex-col">
      {/* Interactive Chat Breakdown Tiles */}

      <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,380px)_minmax(0,1fr)]">
        {/* Health Panel */}
        <Panel
          title="Account health & sync"
          icon={<Icon.Verify size={13} {...ICON} />}
          className={cx(SECTION, "lg:border-r")}
        >
          <Row label="Status">
            <span className="flex items-center gap-1.5">
              <Pill
                size="sm"
                kind="plain"
                dot
                tone={STATE_TONE[seller.state] ?? "neutral"}
                value={seller.state.replace(/_/g, " ")}
              />
              <span className="text-muted">{seller.state_detail}</span>
            </span>
          </Row>
          <Row label="Last checked">
            {seller.last_check_at ? <RelativeTime value={seller.last_check_at} /> : "never"}
          </Row>
          <Row label="Next sync">
            {seller.state === "connected" && seller.next_sync_at ? (
              <RelativeTime value={seller.next_sync_at} />
            ) : (
              "—"
            )}
          </Row>
          <Row label="Unread chats">
            {seller.dialogs.unread_chats ? (
              <Tooltip tip={`${(seller.dialogs.unread ?? 0).toLocaleString()} unread messages in total`} focusable>
                <span className="font-semibold text-good">
                  {seller.dialogs.unread_chats.toLocaleString()} chats (
                  {(seller.dialogs.unread ?? 0).toLocaleString()} unread)
                </span>
              </Tooltip>
            ) : (
              <span className="text-faint">none</span>
            )}
          </Row>
          <Row label="Archived chats">
            {seller.dialogs.archived || <span className="text-faint">none</span>}
          </Row>
          {seller.last_error && (
            <Callout tone={seller.state === "needs_reconnect" ? "warn" : "bad"} compact className="mt-2">
              {seller.last_error}
            </Callout>
          )}
          {seller.state === "needs_reconnect" && (
            <div className="mt-3">
              <Button size="sm" variant="primary" onClick={onReconnect}>
                <Icon.Refresh size={12} {...ICON} />
                Reconnect account
              </Button>
            </div>
          )}
        </Panel>

        {/* Buyers & Price Channels Panel */}
        <BuyersPanel
          seller={seller}
          onConversations={onConversations}
          onImportHistory={onImportHistory}
          importing={importing}
          onHistory={onHistory}
          onOpenChat={onOpenChat}
        />
      </div>

      {/* Sync History Panel */}
      <SyncHistoryPanel phone={seller.phone} onSyncNow={onSyncNow} syncing={syncing} />
    </div>
  );
}

/* ============================================================ Chat Breakdown */

/* ============================================================ Buyers Panel */

function BuyersPanel({
  seller,
  onHistory,
  onOpenChat,
}: {
  seller: SellerRow;
  onConversations: (type?: string) => void;
  onImportHistory: () => void;
  importing: boolean;
  onHistory: () => void;
  onOpenChat: (handle: string, title?: string) => void;
}) {
  const buyers = useQuery({ queryKey: ["buyers", false], queryFn: () => api.buyers() });
  const history = useQuery({
    queryKey: ["seller-history", seller.phone],
    queryFn: () => api.sellerHistory(seller.phone),
    refetchInterval: 15_000,
  });

  const reached = (buyers.data ?? []).filter((buyer) =>
    buyer.sources.some((source) => source.phone === seller.phone),
  );
  const feedsOf = new Map(seller.buyers_reached.map((buyer) => [buyer.key, buyer.price_feeds]));
  const recordOf = new Map((history.data?.buyers ?? []).map((row) => [row.key, row]));

  const extra = (history.data?.buyers ?? []).filter(
    (row) => !reached.some((buyer) => buyer.key === row.key),
  );
  const empty = reached.length === 0 && extra.length === 0;

  return (
    <Panel
      title="Connected buyer bots & feeds"
      meta={
        history.data?.messages
          ? `${history.data.messages.toLocaleString()} messages · ${history.data.posts.toLocaleString()} posts recorded`
          : undefined
      }
      icon={<Icon.Buyers size={13} {...ICON} />}
      className={SECTION}
      busy={buyers.isFetching || history.isFetching}
      bodyClassName={empty ? undefined : "p-0"}
    >
      {empty ? (
        <EmptyState
          title="No buyer bots found yet"
          hint="Scan conversations to link buyer bots and price feeds."
          icon={<Icon.Buyers size={16} {...ICON} />}
          compact
        />
      ) : (
        <ul className="divide-y divide-line">
          {reached.map((buyer) => (
            <BuyerRowItem
              key={buyer.key}
              name={buyer.display_name}
              handle={buyer.bot_handle}
              countries={buyer.price_countries}
              feed={(feedsOf.get(buyer.key) ?? 0) > 0}
              active={buyer.active}
              record={recordOf.get(buyer.key)}
              onOpenHistory={onHistory}
              onOpenChat={() => onOpenChat(buyer.bot_handle, buyer.display_name)}
            />
          ))}
          {extra.map((row) => (
            <BuyerRowItem
              key={row.key}
              name={row.display_name}
              handle="on record"
              countries={null}
              feed={false}
              active={null}
              record={row}
              onOpenHistory={onHistory}
              onOpenChat={() => onOpenChat(row.display_name, row.display_name)}
            />
          ))}
        </ul>
      )}
    </Panel>
  );
}

function BuyerRowItem({
  name,
  handle,
  countries,
  feed,
  active,
  record,
  onOpenHistory,
  onOpenChat,
}: {
  name: string;
  handle: string;
  countries: number | null;
  feed: boolean;
  active: boolean | null;
  record: SellerHistory["buyers"][number] | undefined;
  onOpenHistory: () => void;
  onOpenChat: () => void;
}) {
  return (
    <li className="row-hover flex flex-wrap items-center justify-between gap-3 px-4 py-3">
      <div className="flex min-w-[200px] flex-1 items-center gap-3">
        <div
          className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-accent-soft text-xs font-semibold text-accent"
        >
          {name.slice(0, 1).toUpperCase()}
        </div>
        <div className="min-w-0">
          <p className="truncate font-semibold text-ink">{name}</p>
          <p className="truncate text-xs text-faint">
            <span className="font-mono text-accent">{handle}</span>
            {record && (
              <>
                {" · "}
                <button
                  type="button"
                  className="press hover:text-accent hover:underline font-medium"
                  onClick={onOpenHistory}
                >
                  {record.messages.toLocaleString()} messages
                </button>
              </>
            )}
          </p>
        </div>
      </div>

      {/* Metrics & Tags */}
      <div className="flex flex-wrap items-center gap-1.5">
        {record && record.sold > 0 && (
          <Pill size="sm" kind="plain" tone="good" value={`${record.sold} sold`} />
        )}
        {record && record.received > 0 && (
          <Pill size="sm" kind="plain" tone="info" value={`${record.received} received`} />
        )}
        {record && record.rejected > 0 && (
          <Pill size="sm" kind="plain" tone="bad" value={`${record.rejected} refused`} />
        )}
        {countries !== null && countries > 0 && (
          <span className="font-mono text-2xs text-muted">
            {countries} countries
          </span>
        )}
        {feed && (
          <Pill size="sm" kind="plain" tone="info" value="Price feed" />
        )}
        {active !== null && (
          <Pill size="sm" kind="plain" dot tone={active ? "good" : "neutral"} value={active ? "Active" : "Inactive"} />
        )}

        {/* DIRECT ACTION: Launch Telegram Android Drawer with this Buyer Bot */}
        <Button
          size="sm"
          variant="primary"
          onClick={onOpenChat}
          className="ml-1 rounded-full text-xs"
          title={`Open Telegram conversation with ${name}`}
        >
          <Icon.MessageSquare size={11} {...ICON} />
          Chat
        </Button>
      </div>
    </li>
  );
}

/* ============================================================ Conversations Tab */

const TYPE_OPTIONS = [
  { value: "", label: "All Chats" },
  { value: "bot", label: "Buyer Bots" },
  { value: "channel", label: "Price Channels" },
  { value: "group", label: "Groups" },
  { value: "person", label: "People" },
] as const;

const PAGE_SIZE = 50;

function ConversationsTab({
  phone,
  type,
  onType,
  onOpenConv,
}: {
  phone: string;
  type: string;
  onType: (next: string) => void;
  onReconnect: () => void;
  onOpenConv: (conv: AccountConversation) => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [viewMode, setViewMode] = useState<"cards" | "table">("cards");

  const setType = (next: string) => {
    onType(next);
    setPage(1);
  };
  useEffect(() => setPage(1), [type]);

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

  useEffect(() => {
    if (running) return;
    queryClient.invalidateQueries({ queryKey: ["seller-conversations", phone] });
    queryClient.invalidateQueries({ queryKey: ["seller", phone] });
  }, [running, phone, queryClient]);

  const conversations = useQuery({
    queryKey: ["seller-conversations", phone, q, type, page],
    queryFn: () =>
      api.sellerConversations(phone, {
        q: q || undefined,
        type: type || undefined,
        page,
        page_size: PAGE_SIZE,
      }),
  });

  const rescan = useMutation({
    mutationFn: () =>
      scan.data
        ? api.rescanSellerConversations(phone, true)
        : api.startSellerConversationScan(phone, true),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["seller-scan", phone] }),
    onError: (error) => toast.error("Could not scan", problemOf(error)?.detail),
  });
  // The stock drawer has had *Cancel scan* since the scan did; this panel started the same
  // scan and could only wait for it. The route was there all along, with no caller (5c-2).
  const cancel = useMutation({
    mutationFn: () => api.cancelSellerConversationScan(phone),
    onSuccess: () => {
      toast.success("Scan cancelled");
      queryClient.invalidateQueries({ queryKey: ["seller-scan", phone] });
    },
    onError: (error) => toast.error("Could not cancel the scan", problemOf(error)?.detail),
  });

  const rows = conversations.data?.items ?? [];
  const total = conversations.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const filtered = !!q || !!type;

  return (
    <Panel
      title="Telegram Conversations"
      meta={total ? `${total.toLocaleString()} chats indexed` : undefined}
      icon={<Icon.MessageSquare size={13} {...ICON} />}
      fill
      className={FLUSH}
      busy={conversations.isFetching || running}
      bodyClassName="flex min-h-0 flex-col overflow-hidden p-0"
      actions={
        <div className="flex items-center gap-1.5">
          {/* View Mode Switcher */}
          <Segmented
            value={viewMode}
            onChange={(next) => setViewMode(next as "cards" | "table")}
            options={[
              { value: "cards", label: "Telegram Cards" },
              { value: "table", label: "Table" },
            ]}
            size="sm"
          />
          <Button
            size="sm"
            loading={rescan.isPending || running}
            disabled={running}
            onClick={() => rescan.mutate()}
          >
            <Icon.Refresh size={11} {...ICON} />
            {running ? "Scanning" : "Rescan"}
          </Button>
          {running && (
            <Button size="sm" variant="ghost" loading={cancel.isPending} onClick={() => cancel.mutate()}>
              Cancel scan
            </Button>
          )}
        </div>
      }
    >
      {/* Search & Filter Toolbar */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-line px-3.5 py-2.5">
        <div className="flex flex-wrap items-center gap-2 w-full sm:w-auto">
          <SearchInput
            value={q}
            onChange={(next) => {
              setQ(next);
              setPage(1);
            }}
            placeholder="Search chats by name or handle..."
            className="w-full sm:w-64"
          />
          <div className="overflow-x-auto scroll-x max-w-full">
            <Segmented
              value={type}
              onChange={setType}
              options={TYPE_OPTIONS.map((o) => ({ value: o.value, label: o.label }))}
              size="sm"
            />
          </div>
        </div>
        <div className="flex items-center gap-2">
          {scan.data?.finished_at && !running && (
            <span className="text-2xs text-faint">
              Scanned <RelativeTime value={scan.data.finished_at} />
            </span>
          )}
          {(rows.length > 0 || (scan.data?.total_conversations ?? 0) > 0) && (
            <ExportMenu phone={phone} total={scan.data?.total_conversations ?? total} />
          )}
        </div>
      </div>

      {scan.data?.error && (
        <Callout tone="bad" compact className="m-3">
          {scan.data.error}
        </Callout>
      )}

      {conversations.isLoading ? (
        <div className="p-4">
          <SkeletonText lines={6} />
        </div>
      ) : conversations.isError ? (
        <div className="p-4">
          <ErrorState error={conversations.error} onRetry={() => conversations.refetch()} />
        </div>
      ) : rows.length === 0 ? (
        <EmptyState
          title={filtered ? "No chat matches" : running ? "Reading this account's chats..." : "No conversations yet"}
          hint={filtered ? "Clear the filter or search." : "Press Rescan to index Telegram dialogs."}
          icon={<Icon.MessageSquare size={16} {...ICON} />}
          compact
        />
      ) : viewMode === "cards" ? (
        /* ==================== Telegram Android Chat Cards List ==================== */
        <div className="scroll-area min-h-0 flex-1 divide-y divide-line">
          {rows.map((row) => (
            <TelegramChatCard key={row.id} row={row} onOpen={() => onOpenConv(row)} />
          ))}
        </div>
      ) : (
        /* ==================== Compact Table View ==================== */
        <div className="scroll-area min-h-0 flex-1">
          <table className="w-full border-collapse text-sm" style={{ minWidth: 680 }}>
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
                <ConversationRow key={row.id} row={row} onOpen={() => onOpenConv(row)} />
              ))}
            </tbody>
          </table>
        </div>
      )}

      {total > PAGE_SIZE && (
        <div className="shrink-0 border-t border-line px-3 py-2">
          <Pagination
            page={page}
            pages={pages}
            total={total}
            onPage={setPage}
            pageSize={PAGE_SIZE}
            unit="conversation"
          />
        </div>
      )}
    </Panel>
  );
}

/* ============================================================ Telegram Chat Card Item */

function TelegramChatCard({
  row,
  onOpen,
}: {
  row: AccountConversation;
  onOpen: () => void;
}) {
  const isBot = row.conversation_type === "bot";
  const isChannel = row.conversation_type === "channel";
  const isGroup = row.conversation_type === "group";
  const title = row.title || (row.username ? `@${row.username}` : "Telegram Chat");

  return (
    <div
      tabIndex={0}
      onClick={onOpen}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onOpen();
        }
      }}
      className="press group flex cursor-pointer items-center justify-between gap-3 px-4 py-3 transition-colors hover:bg-sunken"
    >
      <div className="flex min-w-0 flex-1 items-center gap-3">
        {/* Telegram Avatar */}
        <div
          className="relative flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-accent-soft text-sm font-semibold text-accent"
        >
          {title.slice(0, 1).toUpperCase()}
          <span className="absolute -bottom-0.5 -right-0.5 flex h-4 w-4 items-center justify-center rounded-full bg-surface text-ink ring-1 ring-line text-2xs">
            {isBot ? (
              <Icon.Buyers size={10} {...ICON} />
            ) : isChannel ? (
              <Icon.Megaphone size={10} {...ICON} />
            ) : isGroup ? (
              <Icon.Users size={10} {...ICON} />
            ) : (
              <Icon.MessageSquare size={10} {...ICON} />
            )}
          </span>
        </div>

        {/* Title, Snippet, Handle */}
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span className="truncate text-base font-semibold text-ink group-hover:text-accent">
              {title}
            </span>
            {row.details?.verified && (
              <span className="text-accent">
                <Icon.Verify size={13} {...ICON} />
              </span>
            )}
            <Pill size="sm" kind="plain" value={row.conversation_type} />
          </div>

          <div className="mt-0.5 flex items-center gap-2 text-xs text-muted">
            {row.username && (
              <span className="font-mono text-accent">@{row.username}</span>
            )}
            {row.member_count != null && (
              <span className="text-faint">
                {row.member_count.toLocaleString()} members
              </span>
            )}
          </div>
        </div>
      </div>

      {/* Right Column: Time & Unread Badge */}
      <div className="flex shrink-0 flex-col items-end gap-1 text-right">
        <span className="text-xs text-muted">
          {row.last_activity_at ? <RelativeTime value={row.last_activity_at} /> : "—"}
        </span>

        <div className="flex items-center gap-1.5">
          {row.is_pinned && <Icon.Pin size={12} {...ICON} className="text-faint" />}
          {row.is_archived && <Icon.Archive size={12} {...ICON} className="text-faint" />}

          {row.unread_count ? (
            <span className="inline-flex h-[20px] min-w-[20px] items-center justify-center rounded-full bg-good px-1.5 text-2xs font-bold text-good-ink shadow-sm">
              {row.unread_count > 999 ? "999+" : row.unread_count}
            </span>
          ) : null}
        </div>
      </div>
    </div>
  );
}

function ConversationRow({
  row,
  onOpen,
}: {
  row: AccountConversation;
  onOpen: () => void;
}) {
  const icon =
    row.conversation_type === "bot" ? (
      <Icon.Buyers size={14} {...ICON} />
    ) : row.conversation_type === "channel" ? (
      <Icon.Megaphone size={14} {...ICON} />
    ) : row.conversation_type === "person" ? (
      <Icon.Users size={14} {...ICON} />
    ) : (
      <Icon.MessageSquare size={14} {...ICON} />
    );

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
      <td className="px-3 py-2.5">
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
      <td className="px-3 py-2.5">
        <Pill size="sm" kind="plain" value={row.conversation_type} />
      </td>
      <td className="px-3 py-2.5 text-right font-mono tabular-nums text-muted">
        {sized && row.member_count ? row.member_count.toLocaleString() : <span className="text-faint">—</span>}
      </td>
      <td className="px-3 py-2.5 text-right font-mono tabular-nums">
        {row.unread_count ? (
          <span className="inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-good px-1.5 text-2xs font-semibold text-good-ink">
            {row.unread_count > 999 ? "999+" : row.unread_count}
          </span>
        ) : (
          <span className="text-faint">—</span>
        )}
      </td>
      <td className="px-3 py-2.5 text-right text-muted">
        {row.last_activity_at ? <RelativeTime value={row.last_activity_at} /> : <span className="text-faint">—</span>}
      </td>
      <td className="px-2 py-2.5">
        <span className="flex items-center justify-end gap-1 text-faint">
          {row.is_pinned && <Icon.Pin size={12} {...ICON} aria-label="Pinned" />}
          {row.is_archived && <Icon.Archive size={12} {...ICON} aria-label="Archived" />}
        </span>
      </td>
    </tr>
  );
}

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
            All {total.toLocaleString()} conversations of the latest scan.
          </p>
          <MenuItem
            icon={<Icon.Export size={13} {...ICON} />}
            right={<span className="font-mono text-xs text-faint">.xlsx</span>}
            onClick={() => { close(); downloadFile(api.sellerConversationsExportUrl(phone, "xlsx")); }}
          >
            Excel workbook
          </MenuItem>
          <MenuItem
            icon={<Icon.Columns size={13} {...ICON} />}
            right={<span className="font-mono text-xs text-faint">.csv</span>}
            onClick={() => { close(); downloadFile(api.sellerConversationsExportUrl(phone, "csv")); }}
          >
            CSV spreadsheet
          </MenuItem>
          <MenuItem
            icon={<Icon.Document size={13} {...ICON} />}
            right={<span className="font-mono text-xs text-faint">.json</span>}
            onClick={() => { close(); downloadFile(api.sellerConversationsExportUrl(phone, "json")); }}
          >
            JSON data
          </MenuItem>
        </div>
      )}
    </Dropdown>
  );
}

/* ============================================================ History Tab */

const HISTORY_ROWS = 50;

const MEANING_LABEL: Record<string, string> = {
  sold: "Credited",
  received: "Received",
  rejected: "Refused",
  frozen: "Frozen",
  blocked: "Blocked",
  full: "Country full",
  duplicate: "Duplicate",
  secret_required: "Password asked",
  code_requested: "Code asked",
  balance: "Balance",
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

function HistoryTab({
  phone,
  onImport,
  importing,
  autoRefresh,
  onOpenChat,
}: {
  phone: string;
  onImport: () => void;
  importing: boolean;
  autoRefresh: boolean;
  onOpenChat: (handle: string, title?: string) => void;
}) {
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
    }, 250);
    return () => clearTimeout(timer);
  }, [q]);

  const pollInterval = autoRefresh ? 8000 : 60000;

  const summary = useQuery({
    queryKey: ["seller-history", phone],
    queryFn: () => api.sellerHistory(phone),
    refetchInterval: pollInterval,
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
    refetchInterval: pollInterval,
  });

  const posts = useQuery({
    queryKey: ["seller-history-posts", phone, buyer, needle, page],
    queryFn: () =>
      api.sellerHistoryPosts(phone, {
        buyer: buyer || undefined,
        q: needle || undefined,
        page,
        page_size: HISTORY_ROWS,
      }),
    enabled: view === "posts",
    refetchInterval: pollInterval,
  });

  const buyers = summary.data?.buyers ?? [];
  const currentTotal = view === "messages" ? messages.data?.total ?? 0 : posts.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(currentTotal / HISTORY_ROWS));
  const loading = view === "messages" ? messages.isLoading : posts.isLoading;
  const failed = view === "messages" ? messages.error : posts.error;
  const rows = view === "messages" ? messages.data?.items ?? [] : posts.data?.items ?? [];

  return (
    <Panel
      title="Buyer History & Real-Time SMS"
      meta={currentTotal ? `${currentTotal.toLocaleString()} on record` : undefined}
      icon={<Icon.History size={13} {...ICON} />}
      fill
      className={FLUSH}
      busy={messages.isFetching || posts.isFetching}
      bodyClassName="flex min-h-0 flex-col overflow-hidden p-0"
      actions={
        <div className="flex items-center gap-1.5">
          <Segmented
            value={view}
            onChange={(next) => {
              setView(next as "messages" | "posts");
              setPage(1);
            }}
            options={[
              { value: "messages", label: `Bot SMS (${summary.data?.messages ?? 0})` },
              { value: "posts", label: `Channel Posts (${summary.data?.posts ?? 0})` },
            ]}
            size="sm"
          />
          <Button size="sm" loading={importing} onClick={onImport}>
            <Icon.Refresh size={11} {...ICON} />
            Update
          </Button>
        </div>
      }
    >
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-line px-3.5 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <SearchInput
            value={q}
            onChange={(next) => { setQ(next); setPage(1); }}
            placeholder="Search text, numbers or codes..."
            className="w-56"
          />
          <select
            value={buyer}
            onChange={(e) => { setBuyer(e.target.value); setPage(1); }}
            className={selectSmClass}
          >
            <option value="">All buyers</option>
            {buyers.map((b) => (
              <option key={b.key} value={b.key}>
                {b.display_name} ({b.messages})
              </option>
            ))}
          </select>
          {view === "messages" && (
            <select
              value={kind}
              onChange={(e) => { setKind(e.target.value); setPage(1); }}
              className={selectSmClass}
            >
              {KIND_OPTIONS.map((k) => (
                <option key={k.value} value={k.value}>
                  {k.label}
                </option>
              ))}
            </select>
          )}
        </div>
        <div className="flex items-center gap-2">
          {summary.data?.synced_at && (
            <span className="text-2xs text-faint">
              Updated <RelativeTime value={summary.data.synced_at} />
            </span>
          )}
        </div>
      </div>

      {failed ? (
        <ErrorState error={failed} onRetry={() => (view === "messages" ? messages.refetch() : posts.refetch())} />
      ) : loading ? (
        <div className="p-4">
          <SkeletonText lines={8} />
        </div>
      ) : rows.length === 0 ? (
        <EmptyState
          title="No records match"
          hint="Clear the search or filters"
          icon={<Icon.History size={16} {...ICON} />}
          compact
        />
      ) : (
        <div className="scroll-area min-h-0 flex-1">
          <table className="w-full border-collapse text-sm" style={{ minWidth: 680 }}>
            <thead className="thead sticky top-0">
              <tr>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">When</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Buyer</th>
                {view === "messages" ? (
                  <>
                    <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Meaning</th>
                    <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Number</th>
                    <th className="border-b border-line bg-surface px-3 py-2 text-right font-semibold">Amount</th>
                  </>
                ) : (
                  <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Quotes</th>
                )}
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Message Text</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-right font-semibold">Action</th>
              </tr>
            </thead>
            <tbody>
              {view === "messages"
                ? (rows as BuyerMessageRow[]).map((msg) => (
                    <tr key={msg.id} className="row-hover border-b border-line">
                      <td className="whitespace-nowrap px-3 py-2.5 text-muted">
                        <RelativeTime value={msg.sent_at} />
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 font-medium text-ink">
                        {msg.buyer_name}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5">
                        {msg.event_kind ? (
                          <Pill
                            size="sm"
                            kind="plain"
                            tone={KIND_TONE[msg.event_kind] ?? "neutral"}
                            value={MEANING_LABEL[msg.event_kind] ?? msg.event_kind}
                          />
                        ) : (
                          <span className="text-faint">—</span>
                        )}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 font-mono text-ink">
                        {msg.event_phone ? `+${msg.event_phone}` : <span className="text-faint">—</span>}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono tabular-nums text-ink">
                        {msg.price_cents ? money(msg.price_cents) : <span className="text-faint">—</span>}
                      </td>
                      <td className="px-3 py-2.5 text-muted break-words max-w-xs">
                        <span className="line-clamp-2">{msg.text}</span>
                      </td>
                      <td className="px-3 py-2.5 text-right whitespace-nowrap">
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => onOpenChat(msg.buyer_name, msg.buyer_name)}
                          className="text-xs"
                          title="Open live Telegram conversation"
                        >
                          <Icon.MessageSquare size={11} {...ICON} />
                          Chat
                        </Button>
                      </td>
                    </tr>
                  ))
                : (rows as BuyerChannelPostRow[]).map((post) => (
                    <tr key={post.id} className="row-hover border-b border-line">
                      <td className="whitespace-nowrap px-3 py-2.5 text-muted">
                        <RelativeTime value={post.posted_at} />
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 font-medium text-ink">
                        {post.buyer_name}
                        <span className="block text-2xs text-faint truncate max-w-[150px]">
                          {post.channel_title}
                        </span>
                      </td>
                      <td className="px-3 py-2.5">
                        {post.quotes.length ? (
                          <div className="flex flex-wrap gap-1">
                            {post.quotes.map((q, i) => (
                              <span
                                key={i}
                                className="inline-flex items-center gap-1 rounded bg-sunken px-1.5 py-0.5 text-2xs font-mono"
                              >
                                {q.country_iso.toUpperCase()} {money(q.price_cents)}
                              </span>
                            ))}
                          </div>
                        ) : (
                          <span className="text-faint">—</span>
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-muted break-words max-w-sm">
                        <span className="line-clamp-2">{post.text}</span>
                      </td>
                      <td className="px-3 py-2.5 text-right whitespace-nowrap">
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => onOpenChat(post.channel_title || post.buyer_name, post.channel_title)}
                          className="text-xs"
                        >
                          <Icon.Megaphone size={11} {...ICON} />
                          Channel
                        </Button>
                      </td>
                    </tr>
                  ))}
            </tbody>
          </table>
        </div>
      )}

      {currentTotal > HISTORY_ROWS && (
        <div className="shrink-0 border-t border-line px-3 py-2">
          <Pagination
            page={page}
            pages={pages}
            total={currentTotal}
            onPage={setPage}
            pageSize={HISTORY_ROWS}
            unit="row"
          />
        </div>
      )}
    </Panel>
  );
}

/* ============================================================ Sync History Panel */

const HISTORY_PAGE = 10;
const CRON_KINDS = "price_sync";

function SyncHistoryPanel({
  phone,
  onSyncNow,
  syncing,
}: {
  phone: string;
  onSyncNow: () => void;
  syncing: boolean;
}) {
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
    refetchInterval: 20_000,
  });

  const rows = runs.data?.items ?? [];
  const total = runs.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / HISTORY_PAGE));

  return (
    <Panel
      title="Live Sync History"
      meta={total ? `${total} runs recorded` : undefined}
      icon={<Icon.History size={13} {...ICON} />}
      flush
      busy={runs.isFetching}
      loading={runs.isLoading}
      error={runs.error}
      onRetry={() => runs.refetch()}
      bodyClassName="p-0"
      actions={
        <div className="flex items-center gap-1.5">
          <Segmented
            value={scope}
            onChange={(next) => { setScope(next as "account" | "all"); setPage(1); }}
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
        </div>
      }
    >
      {rows.length === 0 ? (
        <EmptyState
          title="No sync runs recorded"
          icon={<Icon.History size={16} {...ICON} />}
          compact
        />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-sm" style={{ minWidth: 640 }}>
            <thead className="thead sticky top-0">
              <tr>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">What</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">When</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-right font-semibold">Took</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-left font-semibold">Result</th>
                <th className="border-b border-line bg-surface px-3 py-2 text-right font-semibold">Items</th>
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
          {run.error && <span className="truncate text-2xs text-bad">{run.error}</span>}
        </span>
      </td>
      <td className="px-3 py-2 text-right font-mono tabular-nums text-muted">
        {run.discovered} / <span className="text-good">{run.updated}</span> /{" "}
        <span className={run.failed ? "text-bad" : ""}>{run.failed}</span>
      </td>
    </tr>
  );
}
