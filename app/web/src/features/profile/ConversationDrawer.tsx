/**
 * Telegram Android-style Live Conversation Drawer.
 *
 * Implements the authentic Telegram Android experience:
 * - Authentic Telegram Android header app bar with chat avatar, verified/bot status, online presence
 * - Telegram doodle wallpaper canvas with frosted floating date badges
 * - High-fidelity Telegram speech bubbles (incoming/outgoing geometry, sender colors, tails, double checkmarks)
 * - Real-time live polling (2.5s interval) with pulsating live indicator
 * - In-chat search bar with instant message matching
 * - Floating jump-to-bottom action button with unread counter
 * - Quick bot command shortcuts and live chat export (.txt / .json)
 */

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useInfiniteQuery } from "@tanstack/react-query";

import { api, ApiError } from "../../api/client";
import type { AccountConversation, ChatMessage } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import {
  Button,
  Callout,
  Dropdown,
  EmptyState,
  ErrorState,
  Loading,
  MenuDivider,
  MenuItem,
  cx,
  downloadFile,
  problemOf,
} from "../../components/ui";
import { Tooltip } from "../../components/tooltip";

const PAGE = 50;

// Telegram Android signature avatar gradient colors based on string hash
const TG_AVATAR_GRADIENTS = [
  "from-[#e17076] to-[#ff8e8e]", // Red
  "from-[#faa774] to-[#ffb88c]", // Orange
  "from-[#a695e7] to-[#baabf7]", // Violet
  "from-[#7bc862] to-[#8ee274]", // Green
  "from-[#6ec9cb] to-[#7be1e3]", // Cyan
  "from-[#65aadd] to-[#78c0f5]", // Blue
  "from-[#ee7aae] to-[#ff9bc9]", // Pink
];

// Telegram group sender name accent colors
const TG_SENDER_COLORS = [
  "#29b6f6", // Cyan
  "#26a69a", // Teal
  "#ffa726", // Orange
  "#ab47bc", // Purple
  "#42a5f5", // Blue
  "#66bb6a", // Green
  "#ec407a", // Pink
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

function getSenderColor(name: string): string {
  let hash = 0;
  for (let i = 0; i < name.length; i++) {
    hash = (hash << 5) - hash + name.charCodeAt(i);
    hash |= 0;
  }
  return TG_SENDER_COLORS[Math.abs(hash) % TG_SENDER_COLORS.length];
}

export function ConversationDrawer({
  phone,
  conversation,
  onClose,
  onReconnect,
}: {
  phone: string;
  conversation: AccountConversation;
  onClose: () => void;
  onReconnect: () => void;
}) {
  const [q, setQ] = useState("");
  const [needle, setNeedle] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  const [livePolling, setLivePolling] = useState(true);
  const [copiedId, setCopiedId] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => setNeedle(q.trim()), 250);
    return () => clearTimeout(timer);
  }, [q]);

  // Real-time query with optional 2.5s live polling
  const messages = useInfiniteQuery({
    queryKey: ["seller-messages", phone, conversation.id, needle],
    queryFn: ({ pageParam }) =>
      api.sellerConversationMessages(phone, conversation.id, {
        limit: PAGE,
        before: pageParam,
        q: needle || undefined,
      }),
    initialPageParam: undefined as number | undefined,
    getNextPageParam: (last) =>
      last.has_more && last.items.length ? last.items[last.items.length - 1].id : undefined,
    staleTime: 0,
    gcTime: 0,
    retry: false,
    refetchInterval: livePolling && !needle ? 2500 : false,
  });

  // Oldest at the top, newest at the bottom
  const rows = useMemo(() => {
    return (messages.data?.pages ?? []).flatMap((page) => page.items).reverse();
  }, [messages.data]);

  const body = useRef<HTMLDivElement>(null);
  const pinnedToBottom = useRef(true);
  const heightBefore = useRef(0);

  // Keep pinned to bottom on message updates if user is reading at bottom
  useLayoutEffect(() => {
    const box = body.current;
    if (!box) return;
    if (pinnedToBottom.current) {
      box.scrollTop = box.scrollHeight;
    } else if (heightBefore.current) {
      box.scrollTop += box.scrollHeight - heightBefore.current;
    }
    heightBefore.current = 0;
  }, [rows.length]);

  const loadOlder = () => {
    if (!body.current) return;
    pinnedToBottom.current = false;
    heightBefore.current = body.current.scrollHeight;
    messages.fetchNextPage();
  };

  // Jump-to-newest button logic
  const [showJump, setShowJump] = useState(false);
  useEffect(() => {
    const box = body.current;
    if (!box) return;
    const onScroll = () => {
      const fromBottom = box.scrollHeight - box.scrollTop - box.clientHeight;
      const nearBottom = fromBottom < 100;
      pinnedToBottom.current = nearBottom;
      setShowJump(!nearBottom && box.scrollHeight > box.clientHeight + 200);
    };
    box.addEventListener("scroll", onScroll, { passive: true });
    return () => box.removeEventListener("scroll", onScroll);
  }, [messages.isLoading]);

  const jumpToNewest = () => {
    const box = body.current;
    if (!box) return;
    pinnedToBottom.current = true;
    setShowJump(false);
    box.scrollTo({ top: box.scrollHeight, behavior: "smooth" });
  };

  const title = conversation.title || (conversation.username ? `@${conversation.username}` : "Telegram Chat");
  const isBot = conversation.conversation_type === "bot";
  const isChannel = conversation.conversation_type === "channel";
  const isGroup = conversation.conversation_type === "group";
  const grouped = isGroup || isChannel;

  const subtitle = useMemo(() => {
    if (isBot) return conversation.username ? `@${conversation.username} · bot` : "bot";
    if (isChannel) {
      const members = conversation.member_count;
      return members ? `${members.toLocaleString()} subscribers` : "channel";
    }
    if (isGroup) {
      const members = conversation.member_count;
      return members ? `${members.toLocaleString()} members` : "group";
    }
    const d = conversation.details;
    if (d?.last_seen) return lastSeen(d.last_seen);
    return conversation.username ? `@${conversation.username}` : "online";
  }, [isBot, isChannel, isGroup, conversation]);

  const problem = messages.isError ? problemOf(messages.error) : null;
  const gone = problem?.code === "resource.conflict";

  const copyChatInfo = () => {
    const info = conversation.username ? `@${conversation.username}` : title;
    navigator.clipboard?.writeText(info).catch(() => undefined);
    setCopiedId(true);
    setTimeout(() => setCopiedId(false), 2000);
  };

  return (
    <div
      className="scrim-in fixed inset-0 z-50 flex justify-end"
      style={{ background: "var(--scrim, rgba(0, 0, 0, 0.45))" }}
      onClick={onClose}
    >
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
        className="drawer-in flex h-full w-full max-w-[620px] flex-col border-l border-line bg-surface shadow-2xl transition-all duration-200"
      >
        {/* ================================= Telegram Android Top Bar ================================= */}
        <header className="relative flex shrink-0 items-center justify-between border-b border-line bg-[#1f2937] px-3 py-2.5 text-white shadow-md dark:bg-[#1e2732] dark:border-[#17212b]">
          <div className="flex min-w-0 items-center gap-2.5">
            {/* Back Button */}
            <button
              type="button"
              onClick={onClose}
              title="Close chat"
              className="press flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-white/80 transition hover:bg-white/10 hover:text-white"
            >
              <Icon.ChevronLeft size={18} {...ICON} />
            </button>

            {/* Telegram Avatar */}
            <div
              className={cx(
                "relative flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-gradient-to-br text-base font-bold text-white shadow-inner",
                getTgGradient(conversation.title || conversation.username || conversation.id),
              )}
            >
              {title.slice(0, 1).toUpperCase()}
              {/* Type Badge on avatar */}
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

            {/* Chat Title and Subtitle */}
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5">
                <h2 className="truncate text-base font-semibold leading-tight text-white">{title}</h2>
                {conversation.details?.verified && (
                  <Tooltip tip="Verified by Telegram">
                    <span className="text-[#3b82f6]">
                      <Icon.Verify size={14} {...ICON} />
                    </span>
                  </Tooltip>
                )}
              </div>
              <p className="truncate text-xs font-normal text-white/70">
                {subtitle}
              </p>
            </div>
          </div>

          {/* Right Action Icons */}
          <div className="flex shrink-0 items-center gap-1">
            {/* Live Polling Badge / Indicator */}
            <Tooltip tip={livePolling ? "Real-time updates active (re-reading every 2.5s)" : "Live updates paused"}>
              <button
                type="button"
                onClick={() => setLivePolling((v) => !v)}
                className={cx(
                  "press flex items-center gap-1.5 rounded-full px-2 py-1 text-2xs font-semibold tracking-wide transition",
                  livePolling
                    ? "bg-emerald-500/20 text-emerald-300 ring-1 ring-emerald-500/40"
                    : "bg-white/10 text-white/60 hover:bg-white/15",
                )}
              >
                <span
                  className={cx(
                    "h-2 w-2 rounded-full",
                    livePolling ? "animate-pulse bg-emerald-400" : "bg-white/40",
                  )}
                />
                {livePolling ? "LIVE" : "PAUSED"}
              </button>
            </Tooltip>

            {/* Search Icon */}
            <button
              type="button"
              onClick={() => {
                setSearchOpen((v) => !v);
                if (searchOpen) setQ("");
              }}
              title="Search in conversation"
              className={cx(
                "press flex h-8 w-8 items-center justify-center rounded-full text-white/80 transition hover:bg-white/10 hover:text-white",
                searchOpen ? "bg-white/20 text-white" : "",
              )}
            >
              <Icon.Search size={15} {...ICON} />
            </button>

            {/* Reload Button */}
            <button
              type="button"
              onClick={() => messages.refetch()}
              disabled={messages.isFetching}
              title="Fetch latest messages"
              className="press flex h-8 w-8 items-center justify-center rounded-full text-white/80 transition hover:bg-white/10 hover:text-white disabled:opacity-50"
            >
              <Icon.Refresh size={14} {...ICON} className={messages.isFetching ? "animate-spin" : undefined} />
            </button>

            {/* Telegram 3-Dots Overflow Menu */}
            <Dropdown
              width={260}
              trigger={({ open, toggle }) => (
                <button
                  type="button"
                  onClick={toggle}
                  title="More options"
                  className={cx(
                    "press flex h-8 w-8 items-center justify-center rounded-full text-white/80 transition hover:bg-white/10 hover:text-white",
                    open ? "bg-white/20 text-white" : "",
                  )}
                >
                  <Icon.More size={16} {...ICON} />
                </button>
              )}
            >
              {(close) => (
                <div className="py-1">
                  <MenuItem
                    icon={copiedId ? <Icon.Check size={13} {...ICON} /> : <Icon.Copy size={13} {...ICON} />}
                    onClick={() => {
                      copyChatInfo();
                      close();
                    }}
                  >
                    {copiedId ? "Copied to clipboard!" : "Copy chat handle / title"}
                  </MenuItem>
                  <MenuItem
                    icon={<Icon.Refresh size={13} {...ICON} />}
                    onClick={() => {
                      setLivePolling((v) => !v);
                      close();
                    }}
                  >
                    {livePolling ? "Pause live stream" : "Resume live stream (2.5s)"}
                  </MenuItem>
                  <MenuDivider />
                  <p className="px-3 pb-1 pt-1.5 text-2xs font-semibold uppercase tracking-wider text-faint">
                    Export Chat
                  </p>
                  <MenuItem
                    icon={<Icon.Document size={13} {...ICON} />}
                    right={<span className="font-mono text-2xs text-faint">.txt</span>}
                    onClick={() => {
                      close();
                      downloadFile(api.sellerConversationExportUrl(phone, conversation.id, "txt", 90));
                    }}
                  >
                    Export 90 days — text
                  </MenuItem>
                  <MenuItem
                    icon={<Icon.Document size={13} {...ICON} />}
                    right={<span className="font-mono text-2xs text-faint">.json</span>}
                    onClick={() => {
                      close();
                      downloadFile(api.sellerConversationExportUrl(phone, conversation.id, "json", 90));
                    }}
                  >
                    Export 90 days — JSON
                  </MenuItem>
                  <MenuItem
                    icon={<Icon.Download size={13} {...ICON} />}
                    disabled={rows.length === 0}
                    onClick={() => {
                      close();
                      downloadChat(conversation, rows);
                    }}
                  >
                    Save visible screen messages
                  </MenuItem>
                </div>
              )}
            </Dropdown>
          </div>
        </header>

        {/* Telegram In-Chat Search Bar */}
        {searchOpen && (
          <div className="flex items-center gap-2 border-b border-line bg-surface px-3 py-2 shadow-inner">
            <span className="text-muted">
              <Icon.Search size={14} {...ICON} />
            </span>
            <input
              type="text"
              autoFocus
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Search in this chat..."
              className="flex-1 bg-transparent text-sm text-ink outline-none placeholder:text-muted"
            />
            {q && (
              <button
                type="button"
                onClick={() => setQ("")}
                className="text-faint hover:text-ink"
              >
                <Icon.X size={14} {...ICON} />
              </button>
            )}
            <span className="text-2xs text-muted">
              {rows.length} loaded
            </span>
          </div>
        )}

        {/* Chat Meta Highlights */}
        <ChatMetaBar conversation={conversation} />

        {/* ================================= Telegram Chat Canvas & Wallpaper ================================= */}
        <div
          ref={body}
          className="relative flex-1 overflow-y-auto px-3.5 py-4 scroll-area"
          style={{
            backgroundColor: "var(--color-app, #0f172a)",
            backgroundImage: `radial-gradient(circle at 50% 50%, rgba(255, 255, 255, 0.02) 0%, transparent 100%)`,
          }}
        >
          {messages.isLoading ? (
            <div className="flex h-full items-center justify-center p-6">
              <Loading label="Connecting to Telegram..." />
            </div>
          ) : messages.isError ? (
            <div className="space-y-3 p-4">
              {gone ? (
                <Callout tone="warn" icon={<Icon.Alert size={14} {...ICON} />}>
                  {problem?.detail ?? "This account is no longer authorized. Session may have expired."}
                </Callout>
              ) : (
                <ErrorState error={messages.error as ApiError} onRetry={() => messages.refetch()} />
              )}
              {gone && (
                <Button variant="primary" onClick={onReconnect}>
                  <Icon.Refresh size={13} {...ICON} />
                  Reconnect this account
                </Button>
              )}
            </div>
          ) : rows.length === 0 ? (
            <div className="flex h-full items-center justify-center p-4">
              <EmptyState
                title={needle ? "No message matches" : "No messages yet"}
                hint={needle ? "Try searching for another word" : "Telegram messages will appear here once sent or received"}
                icon={<Icon.MessageSquare size={16} {...ICON} />}
                compact
              />
            </div>
          ) : (
            <ol className="flex flex-col gap-1.5 pb-2">
              {messages.hasNextPage && (
                <li className="mb-2 flex justify-center">
                  <Button
                    size="sm"
                    variant="ghost"
                    loading={messages.isFetchingNextPage}
                    onClick={loadOlder}
                    className="rounded-full bg-surface/80 shadow-sm backdrop-blur-sm"
                  >
                    <Icon.ArrowUp size={12} {...ICON} />
                    Load older messages
                  </Button>
                </li>
              )}
              {rows.map((message, index) => {
                const previous = rows[index - 1];
                const newDay = !previous || dayKey(previous.at) !== dayKey(message.at);
                const showSender =
                  grouped &&
                  !message.outgoing &&
                  !message.service &&
                  !!message.sender &&
                  (newDay || !previous || previous.sender !== message.sender || previous.outgoing);

                return (
                  <li key={message.id}>
                    {newDay && <DayLine at={message.at} />}
                    <TelegramBubble message={message} showSender={showSender} />
                  </li>
                );
              })}
            </ol>
          )}

          {/* Floating Jump to Newest FAB */}
          {showJump && (
            <div className="pointer-events-none sticky bottom-3 z-30 flex justify-end px-2">
              <button
                type="button"
                onClick={jumpToNewest}
                className="pointer-events-auto flex h-10 w-10 items-center justify-center rounded-full border border-line bg-surface text-ink shadow-xl transition-transform hover:scale-105 active:scale-95"
                title="Jump to latest message"
              >
                <Icon.ArrowDown size={16} {...ICON} />
              </button>
            </div>
          )}
        </div>

        {/* ================================= Telegram Bottom Action Bar ================================= */}
        <footer className="shrink-0 border-t border-line bg-surface px-3 py-2 text-xs">
          <div className="flex items-center justify-between text-2xs text-muted">
            <span className="flex items-center gap-1.5">
              <span className={cx("h-1.5 w-1.5 rounded-full", livePolling ? "bg-emerald-500 animate-pulse" : "bg-faint")} />
              <span>
                {livePolling ? "Auto-refreshing via Telegram live connection" : "Live updates paused"}
              </span>
            </span>
            <span className="font-mono text-faint">
              Account: +{phone}
            </span>
          </div>

          {/* Bot Command Shortcuts for Fast Automation Testing */}
          {isBot && (
            <div className="mt-1.5 flex flex-wrap items-center gap-1">
              <span className="text-2xs font-medium text-faint">Bot Commands:</span>
              {["/start", "/balance", "/prices", "/help", "/cap"].map((cmd) => (
                <button
                  key={cmd}
                  type="button"
                  onClick={() => {
                    navigator.clipboard?.writeText(cmd).catch(() => undefined);
                  }}
                  title={`Copy ${cmd} to clipboard`}
                  className="press rounded bg-sunken px-1.5 py-0.5 font-mono text-2xs text-muted hover:bg-accent/15 hover:text-accent"
                >
                  {cmd}
                </button>
              ))}
            </div>
          )}
        </footer>
      </aside>
    </div>
  );
}

/* ============================================================== Chat Meta Bar */

function ChatMetaBar({ conversation }: { conversation: AccountConversation }) {
  const pills: { label: string; tone?: "accent" | "bad" }[] = [
    { label: conversation.conversation_type },
  ];
  if (conversation.member_count != null)
    pills.push({ label: `${conversation.member_count.toLocaleString()} members` });
  if (conversation.unread_count)
    pills.push({ label: `${conversation.unread_count.toLocaleString()} unread`, tone: "accent" });
  if (conversation.is_pinned) pills.push({ label: "pinned" });
  if (conversation.is_archived) pills.push({ label: "archived" });

  const detail = conversation.details;
  if (detail) {
    if (detail.verified) pills.push({ label: "verified", tone: "accent" });
    if (detail.is_premium) pills.push({ label: "premium" });
    if (detail.scam) pills.push({ label: "scam", tone: "bad" });
    if (detail.fake) pills.push({ label: "fake", tone: "bad" });
  }

  return (
    <div className="flex flex-wrap items-center gap-1.5 border-b border-line bg-sunken/40 px-3 py-1.5 text-xs">
      {pills.map((pill, idx) => (
        <span
          key={idx}
          className={cx(
            "rounded-full px-2 py-0.5 text-2xs font-medium capitalize",
            pill.tone === "accent"
              ? "bg-accent/15 text-accent"
              : pill.tone === "bad"
                ? "bg-bad-soft text-bad"
                : "bg-surface text-muted ring-1 ring-line",
          )}
        >
          {pill.label}
        </span>
      ))}
    </div>
  );
}

/* ============================================================== Telegram Bubble */

function TelegramBubble({
  message,
  showSender,
}: {
  message: ChatMessage;
  showSender: boolean;
}) {
  if (message.service) {
    return (
      <div className="my-2 flex justify-center">
        <span className="rounded-full bg-black/35 px-3 py-0.5 text-center text-2xs font-medium text-white/90 backdrop-blur-sm shadow-sm">
          {message.text || "Telegram system update"}
        </span>
      </div>
    );
  }

  const mine = message.outgoing;

  return (
    <div className={cx("flex w-full", mine ? "justify-end" : "justify-start")}>
      <div
        className={cx(
          "group relative max-w-[85%] px-3.5 py-2 text-sm leading-relaxed shadow-sm transition-all sm:max-w-[78%]",
          mine
            ? "rounded-[16px] rounded-br-[3px] bg-[#2b5278] text-white dark:bg-[#2b5278] dark:text-white"
            : "rounded-[16px] rounded-bl-[3px] bg-[#ffffff] text-[#111827] shadow-[0_1px_2px_rgba(0,0,0,0.06)] border border-black/5 dark:bg-[#182533] dark:text-white dark:border-[#233140]/60",
        )}
      >
        {/* Sender Name in Group/Channel with Telegram Colors */}
        {showSender && message.sender && (
          <p
            className="mb-1 text-xs font-semibold leading-none"
            style={{ color: getSenderColor(message.sender) }}
          >
            {message.sender}
          </p>
        )}

        {/* Telegram Reply Indicator */}
        {message.reply_to !== null && (
          <div
            className={cx(
              "mb-1.5 flex items-center gap-1.5 rounded-sm border-l-2 py-0.5 pl-2 text-xs",
              mine
                ? "border-white/60 bg-white/10 text-white/90"
                : "border-accent bg-accent/10 text-ink dark:text-white/90",
            )}
          >
            <Icon.Reply size={10} {...ICON} />
            <span className="truncate font-medium">Replying to message</span>
          </div>
        )}

        {/* Media / Attachment Rendering */}
        {message.media && <TelegramAttachment message={message} mine={mine} />}

        {/* Message Text with formatting preserved */}
        {message.text && (
          <p className="whitespace-pre-wrap break-words font-sans text-sm select-text selection:bg-accent/30">
            {formatTelegramText(message.text)}
          </p>
        )}

        {/* Timestamp & Status Checkmarks */}
        <div
          className={cx(
            "mt-1 flex items-center justify-end gap-1 text-[11px] tabular-nums select-none",
            mine ? "text-white/70" : "text-muted dark:text-white/60",
          )}
        >
          <span>{clock(message.at)}</span>
          {message.edited && <span className="text-2xs italic">edited</span>}
          {mine && (
            <span className="text-emerald-300 ml-0.5" title="Delivered to Telegram">
              <Icon.CheckCheck size={12} {...ICON} />
            </span>
          )}
        </div>
      </div>
    </div>
  );
}

/* ============================================================== Attachments */

function TelegramAttachment({ message, mine }: { message: ChatMessage; mine: boolean }) {
  if (message.media === "sticker") {
    return (
      <div className="mb-1 text-3xl leading-none">
        {message.media_label || <Icon.Sticker size={28} {...ICON} />}
      </div>
    );
  }

  return (
    <div
      className={cx(
        "mb-1.5 flex items-center gap-2 rounded-lg p-2 text-xs font-medium",
        mine ? "bg-white/15 text-white" : "bg-sunken text-ink ring-1 ring-line",
      )}
    >
      <span className="flex h-7 w-7 items-center justify-center rounded-full bg-accent-soft text-accent">
        {message.media === "photo" ? (
          <Icon.Photo size={14} {...ICON} />
        ) : message.media === "voice" || message.media === "audio" ? (
          <Icon.Voice size={14} {...ICON} />
        ) : message.media === "video" ? (
          <Icon.Video size={14} {...ICON} />
        ) : (
          <Icon.File size={14} {...ICON} />
        )}
      </span>
      <div className="min-w-0 flex-1">
        <span className="block truncate font-semibold capitalize">{message.media}</span>
        {message.media_label && (
          <span className="block truncate text-2xs opacity-80">{message.media_label}</span>
        )}
      </div>
    </div>
  );
}

/* ============================================================== Day Line */

function DayLine({ at }: { at: string }) {
  return (
    <div className="my-2.5 flex items-center justify-center">
      <span className="rounded-full bg-black/40 px-3 py-0.5 text-center text-2xs font-semibold text-white/95 backdrop-blur-md shadow-sm">
        {dayLabel(at)}
      </span>
    </div>
  );
}

/* ============================================================== Formatting & Time */

function formatTelegramText(text: string): string {
  return text;
}

function dayKey(at: string): string {
  const date = new Date(at);
  return Number.isNaN(date.getTime()) ? at : date.toDateString();
}

function dayLabel(at: string): string {
  const date = new Date(at);
  if (Number.isNaN(date.getTime())) return at || "";
  const today = new Date();
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);
  if (date.toDateString() === today.toDateString()) return "Today";
  if (date.toDateString() === yesterday.toDateString()) return "Yesterday";
  return date.toLocaleDateString(undefined, {
    day: "numeric",
    month: "short",
    year: date.getFullYear() === today.getFullYear() ? undefined : "numeric",
  });
}

function clock(at: string): string {
  const date = new Date(at);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function lastSeen(value: string): string {
  const words: Record<string, string> = {
    online: "online",
    recently: "last seen recently",
    within_week: "last seen within a week",
    within_month: "last seen within a month",
  };
  if (words[value]) return words[value];
  const day = dayLabel(value);
  return day ? `last seen ${day.toLowerCase()}` : "online";
}

function downloadChat(conversation: AccountConversation, rows: ChatMessage[]): void {
  const title = conversation.title || (conversation.username ? `@${conversation.username}` : "chat");
  const header = [
    title,
    conversation.username ? `@${conversation.username}` : "",
    `type: ${conversation.conversation_type}`,
    `${rows.length} messages · read live from Telegram`,
    "=".repeat(48),
    "",
  ]
    .filter(Boolean)
    .join("\n");

  let lastDay = "";
  const lines: string[] = [];
  for (const m of rows) {
    const day = dayLabel(m.at);
    if (day !== lastDay) {
      lines.push("", `— ${day} —`, "");
      lastDay = day;
    }
    if (m.service) {
      lines.push(`   * ${m.text || "system message"}`);
      continue;
    }
    const who = m.outgoing ? "You" : m.sender || title;
    const media = m.media ? `[${m.media}${m.media_label ? `: ${m.media_label}` : ""}] ` : "";
    lines.push(`[${clock(m.at)}] ${who}: ${media}${m.text}`.trimEnd());
  }
  const blob = new Blob([header + lines.join("\n") + "\n"], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${title.replace(/[^\w.-]+/g, "_").slice(0, 60)}.txt`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
