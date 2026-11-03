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

import type { ReactNode } from "react";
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
import { Flag } from "../../components/flag";
import { Pagination } from "../../components/table";
import { ConnectAccountModal, DialogPicker } from "./ConnectAccount";
import { ConversationDrawer } from "./ConversationDrawer";
import { EditSellerModal, SellerAvatar } from "./ProfilePage";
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

function inferCountry(phone: string): string {
  const p = phone.replace(/^\+/, "");
  if (p.startsWith("880")) return "bd";
  if (p.startsWith("44")) return "gb";
  if (p.startsWith("58")) return "ve";
  if (p.startsWith("1")) return "us";
  if (p.startsWith("34")) return "es";
  if (p.startsWith("52")) return "mx";
  if (p.startsWith("49")) return "de";
  if (p.startsWith("66")) return "th";
  if (p.startsWith("7")) return "ru";
  if (p.startsWith("998")) return "uz";
  if (p.startsWith("966")) return "sa";
  if (p.startsWith("380")) return "ua";
  return "";
}

// Telegram Android signature avatar gradient colors
const TG_AVATAR_GRADIENTS = [
  "from-[#e17076] to-[#ff8e8e]",
  "from-[#faa774] to-[#ffb88c]",
  "from-[#a695e7] to-[#baabf7]",
  "from-[#7bc862] to-[#8ee274]",
  "from-[#6ec9cb] to-[#7be1e3]",
  "from-[#65aadd] to-[#78c0f5]",
  "from-[#ee7aae] to-[#ff9bc9]",
];

function getTgGradient(seed: string | number): string {
  const str = String(seed || "chat");
  let hash = 0;
  for (let i = 0; i < str.length; i++) {
    hash = (hash << 5) - hash + str.charCodeAt(i);
    hash |= 0;
  }
  return TG_AVATAR_GRADIENTS[Math.abs(hash) % TG_AVATAR_GRADIENTS.length];
}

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
  const buyersQuery = useQuery({ queryKey: ["buyers", false], queryFn: () => api.buyers() });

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
  const iso = inferCountry(phone);

  return (
    <Page>
      {/* ================================= Hero Header ================================= */}
      <div className="border-b border-line bg-surface px-4 py-3 shadow-sm sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-3.5">
            {/* Account Avatar with status ring */}
            <div className="relative shrink-0">
              {data ? (
                <SellerAvatar seller={data} size={48} />
              ) : (
                <div className="h-12 w-12 rounded-full bg-sunken animate-pulse" />
              )}
              {data && (
                <span
                  className={cx(
                    "absolute -bottom-0.5 -right-0.5 h-3.5 w-3.5 rounded-full border-2 border-surface",
                    data.state === "connected"
                      ? "bg-emerald-500 animate-pulse"
                      : data.state === "paused"
                        ? "bg-amber-400"
                        : "bg-rose-500",
                  )}
                  title={`Status: ${data.state}`}
                />
              )}
            </div>

            {/* Account Identifiers */}
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="truncate text-lg font-bold leading-tight text-ink sm:text-xl">
                  {name}
                </h1>
                {iso && <Flag iso={iso} size={18} className="shrink-0" />}
                {data && (
                  <Pill
                    size="sm"
                    kind="plain"
                    dot
                    tone={STATE_TONE[data.state] ?? "neutral"}
                    value={data.state.replace(/_/g, " ")}
                  />
                )}
                {data?.role && (
                  <span className="rounded bg-accent/15 px-1.5 py-0.5 text-2xs font-semibold text-accent uppercase tracking-wider">
                    {ROLE_LABEL[data.role] ?? data.role}
                  </span>
                )}
              </div>

              <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
                <span className="font-mono text-ink">+{phone}</span>
                {data?.username && (
                  <span className="flex items-center gap-1 font-medium text-accent">
                    @{data.username}
                  </span>
                )}
                {data?.telegram_user_id && (
                  <span className="text-faint">
                    TG-ID: <strong className="font-mono font-normal text-muted">{data.telegram_user_id}</strong>
                  </span>
                )}
                {data && (
                  <span className="text-faint">
                    Added <RelativeTime value={data.created_at} />
                  </span>
                )}
              </div>
            </div>
          </div>

          {/* Quick Actions & Live Controls */}
          {data && (
            <div className="flex flex-wrap items-center gap-2">
              {/* Current Balance Display */}
              <div className="flex items-center gap-1.5 rounded-lg border border-good/25 bg-good/10 px-3 py-1 shadow-2xs">
                <span className="text-2xs font-semibold uppercase tracking-wider text-muted">Balance:</span>
                <span className="font-mono text-sm font-bold text-good">
                  {money(data.total_balance_cents ?? 0)}
                </span>
              </div>

              {/* Real-Time Auto Refresh Ticker Selector */}
              <Dropdown
                width={190}
                trigger={({ toggle }) => (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={toggle}
                    className={cx("border border-line", autoRefreshSec > 0 ? "text-emerald-500 font-semibold" : "")}
                  >
                    <span
                      className={cx(
                        "h-2 w-2 rounded-full",
                        autoRefreshSec > 0 ? "bg-emerald-500 animate-pulse" : "bg-faint",
                      )}
                    />
                    {autoRefreshSec > 0 ? `Live: ${autoRefreshSec}s` : "Live: Off"}
                    <Icon.ChevronDown size={11} {...ICON} />
                  </Button>
                )}
              >
                {(close) => (
                  <div className="py-1 text-xs">
                    <p className="px-3 py-1 font-semibold text-faint uppercase text-2xs">
                      Live Stream Interval
                    </p>
                    <MenuItem onClick={() => { setAutoRefreshSec(5); close(); }}>
                      Every 5 seconds {autoRefreshSec === 5 ? "✓" : ""}
                    </MenuItem>
                    <MenuItem onClick={() => { setAutoRefreshSec(10); close(); }}>
                      Every 10 seconds {autoRefreshSec === 10 ? "✓" : ""}
                    </MenuItem>
                    <MenuItem onClick={() => { setAutoRefreshSec(30); close(); }}>
                      Every 30 seconds {autoRefreshSec === 30 ? "✓" : ""}
                    </MenuItem>
                    <MenuDivider />
                    <MenuItem onClick={() => { setAutoRefreshSec(0); close(); }}>
                      Pause auto-refresh {autoRefreshSec === 0 ? "✓" : ""}
                    </MenuItem>
                  </div>
                )}
              </Dropdown>

              {/* Direct Quick Launcher: Open Buyer Bot Telegram Drawer */}
              <Dropdown
                width={250}
                trigger={({ toggle }) => (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={toggle}
                    className="border border-line"
                    title="Open live chat with a buyer bot"
                  >
                    <Icon.MessageSquare size={12} {...ICON} />
                    Open Buyer Chat
                    <Icon.ChevronDown size={11} {...ICON} />
                  </Button>
                )}
              >
                {(close) => (
                  <div className="py-1 text-xs">
                    <p className="px-3 py-1 font-semibold text-faint uppercase text-2xs">
                      Live Telegram Buyer Bots
                    </p>
                    {(buyersQuery.data ?? []).map((buyer) => (
                      <MenuItem
                        key={buyer.key}
                        icon={<Icon.Buyers size={13} {...ICON} />}
                        right={<span className="font-mono text-2xs text-faint">{buyer.bot_handle}</span>}
                        onClick={() => {
                          close();
                          openChatByHandle(buyer.bot_handle, buyer.display_name);
                        }}
                      >
                        {buyer.display_name}
                      </MenuItem>
                    ))}
                  </div>
                )}
              </Dropdown>

              {needsReconnect ? (
                <Button size="sm" variant="primary" onClick={() => setReconnecting(true)}>
                  <Icon.Refresh size={12} {...ICON} />
                  Reconnect
                </Button>
              ) : (
                <Button
                  size="sm"
                  loading={sync.isPending}
                  disabled={data.state === "cooldown"}
                  onClick={() => sync.mutate()}
                  title="Check Telegram session and refresh dialogs"
                >
                  <Icon.Refresh size={12} {...ICON} />
                  Sync now
                </Button>
              )}

              {/* More Actions Dropdown */}
              <Dropdown
                width={220}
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
                      {data.active ? "Pause selling" : "Resume selling"}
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
                        toast.success("Copied", "Phone number on clipboard.");
                      }}
                    >
                      Copy phone number
                    </MenuItem>
                    <MenuDivider />
                    <MenuItem icon={<Icon.Link size={13} {...ICON} />} tone="danger" onClick={() => { close(); setDisconnecting(true); }}>
                      Disconnect (keep its record)
                    </MenuItem>
                    <MenuItem icon={<Icon.Delete size={13} {...ICON} />} tone="danger" onClick={() => { close(); setDeleting(true); }}>
                      Delete account and records
                    </MenuItem>
                  </div>
                )}
              </Dropdown>
            </div>
          )}
        </div>
      </div>

      {/* ================================= Tabs Header ================================= */}
      <div className="border-b border-line bg-surface">
        <div className="flex items-center gap-0.5 overflow-x-auto scroll-x px-3 sm:px-6">
          {([
            { value: "overview", label: "Overview", icon: <Icon.Dashboard size={13} {...ICON} /> },
            {
              value: "conversations",
              label: "Conversations",
              icon: <Icon.MessageSquare size={13} {...ICON} />,
              count: data?.conversations,
            },
            {
              value: "history",
              label: "Buyer history",
              icon: <Icon.History size={13} {...ICON} />,
              count: data?.history_messages,
            },
            {
              value: "dialogs",
              label: "Bots & channels",
              icon: <Icon.Link size={13} {...ICON} />,
              count: data ? data.bots + data.groups + data.channels : undefined,
            },
          ] as const).map((entry) => {
            const active = tab === entry.value;
            return (
              <button
                key={entry.value}
                type="button"
                onClick={() => setTab(entry.value)}
                className={cx(
                  "press relative flex h-[42px] shrink-0 items-center gap-2 whitespace-nowrap px-3 text-sm font-medium transition-colors",
                  active ? "text-ink font-semibold" : "text-muted hover:text-ink",
                )}
              >
                <span className={active ? "text-accent" : "text-faint"}>{entry.icon}</span>
                {entry.label}
                {"count" in entry && entry.count ? (
                  <span
                    className={cx(
                      "rounded-full px-1.5 py-0.5 text-2xs font-semibold tabular-nums",
                      active ? "bg-accent-soft text-accent" : "bg-neutral-soft text-neutral",
                    )}
                  >
                    {entry.count}
                  </span>
                ) : null}
                {active && <span className="absolute inset-x-2 -bottom-px h-[2px] rounded-t bg-accent" />}
              </button>
            );
          })}
        </div>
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
      <ChatBreakdown seller={seller} onOpen={onConversations} />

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
                <span className="font-semibold text-emerald-500">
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

function ChatBreakdown({ seller, onOpen }: { seller: SellerRow; onOpen: (type?: string) => void }) {
  const d = seller.dialogs ?? {};
  const facts: { label: string; value: number; type?: string; icon: ReactNode; highlight?: boolean }[] = [
    {
      label: "All Chats",
      value: seller.conversations || d.total || 0,
      icon: <Icon.MessageSquare size={13} {...ICON} />,
    },
    {
      label: "Buyer Bots",
      value: d.bots ?? 0,
      type: "bot",
      icon: <Icon.Buyers size={13} {...ICON} />,
      highlight: true,
    },
    {
      label: "Price Channels",
      value: d.channels ?? 0,
      type: "channel",
      icon: <Icon.Megaphone size={13} {...ICON} />,
      highlight: true,
    },
    {
      label: "Groups",
      value: d.groups ?? 0,
      type: "group",
      icon: <Icon.Users size={13} {...ICON} />,
    },
    {
      label: "Private / People",
      value: d.private ?? 0,
      type: "person",
      icon: <Icon.Users size={13} {...ICON} />,
    },
  ];

  return (
    <div className="panel overflow-hidden rounded-none border-x-0 border-t-0 shadow-none">
      <div className="grid grid-cols-2 gap-px bg-line sm:grid-cols-3 lg:grid-cols-5">
        {facts.map((fact) => (
          <Tooltip
            tip={fact.type ? `View only ${fact.label.toLowerCase()}` : "View all conversations"}
            key={fact.label}
          >
            <button
              type="button"
              onClick={() => onOpen(fact.type)}
              className={cx(
                "press group flex items-center gap-2 sm:gap-3 bg-surface px-2.5 sm:px-4 py-2 sm:py-3 text-left transition-colors hover:bg-sunken",
                fact.highlight ? "border-b-2 border-accent" : "",
              )}
            >
              <span
                className={cx(
                  "flex h-7 w-7 sm:h-8 sm:w-8 shrink-0 items-center justify-center rounded-lg transition-colors",
                  fact.highlight
                    ? "bg-accent/15 text-accent"
                    : "bg-sunken text-muted group-hover:text-accent",
                )}
              >
                {fact.icon}
              </span>
              <span className="min-w-0">
                <span className="block font-mono text-base sm:text-lg font-bold leading-none tabular-nums text-ink">
                  {fact.value.toLocaleString()}
                </span>
                <span className="mt-1 block text-3xs sm:text-2xs font-semibold uppercase tracking-wider text-muted truncate">
                  {fact.label}
                </span>
              </span>
            </button>
          </Tooltip>
        ))}
      </div>
    </div>
  );
}

/* ============================================================ Buyers Panel */

function BuyersPanel({
  seller,
  onImportHistory,
  importing,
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
      hint={
        history.data?.messages
          ? `${history.data.messages.toLocaleString()} messages · ${history.data.posts.toLocaleString()} posts recorded`
          : undefined
      }
      icon={<Icon.Buyers size={13} {...ICON} />}
      className={SECTION}
      busy={buyers.isFetching || history.isFetching}
      bodyClassName={empty ? undefined : "p-0"}
      actions={
        <>
          <Button size="sm" variant="ghost" onClick={onHistory}>
            <Icon.OpenExternal size={11} {...ICON} />
            Buyer history
          </Button>
          <Button size="sm" loading={importing} onClick={onImportHistory}>
            <Icon.Refresh size={11} {...ICON} />
            Update record
          </Button>
        </>
      }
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
          className={cx(
            "flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-gradient-to-br text-xs font-bold text-white shadow-inner",
            getTgGradient(name),
          )}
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

  const rows = conversations.data?.items ?? [];
  const total = conversations.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const filtered = !!q || !!type;

  return (
    <Panel
      title="Telegram Conversations"
      hint={total ? `${total.toLocaleString()} chats indexed` : undefined}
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
      className="press group flex cursor-pointer items-center justify-between gap-3 px-4 py-3 transition-colors hover:bg-sunken/60"
    >
      <div className="flex min-w-0 flex-1 items-center gap-3">
        {/* Telegram Avatar */}
        <div
          className={cx(
            "relative flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-gradient-to-br text-sm font-bold text-white shadow-inner",
            getTgGradient(title),
          )}
        >
          {title.slice(0, 1).toUpperCase()}
          <span className="absolute -bottom-0.5 -right-0.5 flex h-4 w-4 items-center justify-center rounded-full bg-surface text-ink ring-1 ring-line text-[9px]">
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
              <span className="text-[#3b82f6]">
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
            <span className="inline-flex h-[20px] min-w-[20px] items-center justify-center rounded-full bg-emerald-500 px-1.5 text-2xs font-bold text-white shadow-sm">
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
          <span className="inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-emerald-500 px-1.5 text-2xs font-semibold text-white">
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
  const rows = view === "messages" ? messages.data?.items ?? [] : posts.data?.items ?? [];

  return (
    <Panel
      title="Buyer History & Real-Time SMS"
      hint={currentTotal ? `${currentTotal.toLocaleString()} on record` : undefined}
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
            className="rounded border border-line bg-surface px-2 py-1 text-xs text-ink"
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
              className="rounded border border-line bg-surface px-2 py-1 text-xs text-ink"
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

      {loading ? (
        <div className="p-4">
          <SkeletonText lines={8} />
        </div>
      ) : rows.length === 0 ? (
        <EmptyState
          title="No records matching filter"
          hint="Try clearing your search or filters."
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
      hint={total ? `${total} runs recorded` : undefined}
      icon={<Icon.History size={13} {...ICON} />}
      className="rounded-none border-0 shadow-none"
      busy={runs.isFetching}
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
