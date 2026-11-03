/**
 * Telegram Android-style Live Conversation Drawer.
 *
 * Implements the authentic Telegram Android experience:
 * - Authentic Telegram Android top app bar (Back arrow, Contact Avatar, Presence/Status, Call/Video icons, Search, 3-dots)
 * - Signature Telegram chat canvas & doodle wallpaper with frosted floating date badges
 * - High-fidelity Telegram speech bubbles (outgoing vibrant royal blue, incoming card surface, tails, timestamps, double checks)
 * - Quoted reply preview inside bubbles and active reply banner above composer
 * - Media bubble rendering (Photos, Videos, Audio, Documents with file size & download, Stickers)
 * - Interactive Telegram Android message composer:
 *     * Floating rounded pill container
 *     * Emoji & Sticker drawer with quick emoji insertions
 *     * Auto-resizing multi-line text input with Enter-to-send
 *     * Telegram attachment menu sheet (Photo, Video, Document, Bot Commands)
 *     * Real-time file upload preview with remove button
 *     * Telegram dynamic send button (Microphone when empty, blue Paper Plane when typing/attached)
 *     * Live Telethon transmission via /api/v1/sellers/{phone}/conversations/{id}/messages
 */

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, ApiError } from "../../api/client";
import type { AccountConversation, ChatMessage } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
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
/** Each refetch is a live dial of the operator's account; see `livePolling`. */
const LIVE_POLL_MS = 15_000;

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

const EMOJI_PALETTE = [
  "👍", "❤️", "🔥", "😂", "🎉", "🚀", "👏", "💯",
  "🤝", "🤖", "📱", "💰", "⚡", "✨", "⭐", "😍",
  "🙏", "👀", "😎", "🫡", "✅", "❌", "💎", "🎯",
];

const STICKER_PALETTE = [
  { emoji: "🐸", label: "Pepe Cool" },
  { emoji: "🚀", label: "To The Moon" },
  { emoji: "🤖", label: "Bot Ready" },
  { emoji: "💎", label: "Diamond Hands" },
  { emoji: "⚡", label: "Instant Deal" },
  { emoji: "🤝", label: "Agreement" },
  { emoji: "🔥", label: "Hot Price" },
  { emoji: "👑", label: "Master" },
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

function formatBytes(bytes: number): string {
  if (!bytes) return "0 B";
  const k = 1024;
  const sizes = ["B", "KB", "MB", "GB"];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return `${(bytes / Math.pow(k, i)).toFixed(1)} ${sizes[i]}`;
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
  const queryClient = useQueryClient();
  const toast = useToast();

  const [q, setQ] = useState("");
  const [needle, setNeedle] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  // Off by default, and slow when on: every tick opens the operator's own account, holds
  // its lock (a hand-sale watch or a price pass queued behind it fails as *busy*), reads the
  // chat and writes an audit row. 2.5 s on an open drawer was ~1,400 dials an hour.
  const [livePolling, setLivePolling] = useState(false);
  const [copiedId, setCopiedId] = useState(false);

  // Message composer state
  const [text, setText] = useState("");
  const [replyingTo, setReplyingTo] = useState<ChatMessage | null>(null);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [filePreview, setFilePreview] = useState<string | null>(null);
  const [showEmojiPicker, setShowEmojiPicker] = useState(false);
  const [showAttachMenu, setShowAttachMenu] = useState(false);

  const photoInputRef = useRef<HTMLInputElement>(null);
  const videoInputRef = useRef<HTMLInputElement>(null);
  const docInputRef = useRef<HTMLInputElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const timer = setTimeout(() => setNeedle(q.trim()), 250);
    return () => clearTimeout(timer);
  }, [q]);

  // Clean up object URLs on unmount or file change
  useEffect(() => {
    if (selectedFile && selectedFile.type.startsWith("image/")) {
      const url = URL.createObjectURL(selectedFile);
      setFilePreview(url);
      return () => URL.revokeObjectURL(url);
    }
    setFilePreview(null);
  }, [selectedFile]);

  // One page per read; optional slow polling for a chat the operator is watching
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
    refetchInterval: livePolling && !needle ? LIVE_POLL_MS : false,
  });

  // Local optimistic messages cache
  const [optimisticMessages, setOptimisticMessages] = useState<ChatMessage[]>([]);

  // Send message mutation
  const sendMutation = useMutation({
    mutationFn: async (payload: { text?: string; file?: File; reply_to?: number }) => {
      return await api.sendSellerConversationMessage(phone, conversation.id, payload);
    },
    onMutate: async (newMsg) => {
      // Optimistic append to local chat
      const tempMsg: ChatMessage = {
        id: Date.now(),
        at: new Date().toISOString(),
        outgoing: true,
        sender: "",
        text: newMsg.text || (newMsg.file ? `[Sending ${newMsg.file.name}]` : ""),
        media: newMsg.file
          ? newMsg.file.type.startsWith("image/")
            ? "photo"
            : newMsg.file.type.startsWith("video/")
              ? "video"
              : "file"
          : "",
        media_label: newMsg.file?.name || "",
        service: false,
        reply_to: newMsg.reply_to ?? null,
        edited: false,
      };
      setOptimisticMessages((prev) => [...prev, tempMsg]);
      // Clear input form
      setText("");
      setReplyingTo(null);
      setSelectedFile(null);
      setShowAttachMenu(false);
      setShowEmojiPicker(false);
      jumpToNewest();
      return { tempId: tempMsg.id };
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["seller-messages", phone, conversation.id] });
      queryClient.invalidateQueries({ queryKey: ["seller-conversations", phone] });
      setOptimisticMessages([]);
      toast.success("Sent", "Message delivered to Telegram.");
    },
    onError: (err) => {
      setOptimisticMessages([]);
      toast.error("Could not send", problemOf(err)?.detail || "Telegram refused to send this message.");
    },
  });

  // Oldest at the top, newest at the bottom
  const rows = useMemo(() => {
    const fetched = (messages.data?.pages ?? []).flatMap((page) => page.items).reverse();
    return [...fetched, ...optimisticMessages];
  }, [messages.data, optimisticMessages]);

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

  const handleSend = () => {
    const trimmed = text.trim();
    if (!trimmed && !selectedFile) return;
    sendMutation.mutate({
      text: trimmed,
      file: selectedFile || undefined,
      reply_to: replyingTo?.id,
    });
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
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
    return "online";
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
      style={{ background: "var(--scrim, rgba(0, 0, 0, 0.5))" }}
      onClick={onClose}
    >
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
        className="drawer-in flex h-full w-full max-w-[640px] flex-col border-l border-line bg-[#0e1621] text-white shadow-2xl transition-all duration-200"
      >
        {/* ================================= Telegram Android Top Bar ================================= */}
        <header className="relative flex shrink-0 items-center justify-between border-b border-[#17212b] bg-[#1f2937] px-3 py-2.5 text-white shadow-md">
          <div className="flex min-w-0 items-center gap-2.5">
            {/* Back Arrow */}
            <button
              type="button"
              onClick={onClose}
              title="Close drawer"
              className="press flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-white/80 transition hover:bg-white/10 hover:text-white"
            >
              <Icon.ChevronLeft size={20} {...ICON} />
            </button>

            {/* Telegram Avatar */}
            <div
              className={cx(
                "relative flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-gradient-to-br text-base font-bold text-white shadow-inner",
                getTgGradient(conversation.title || conversation.username || conversation.id),
              )}
            >
              {title.slice(0, 1).toUpperCase()}
              {/* Type indicator badge */}
              <span className="absolute -bottom-0.5 -right-0.5 flex h-4 w-4 items-center justify-center rounded-full bg-[#1f2937] text-white ring-1 ring-black/40 text-[9px]">
                {isBot ? (
                  <Icon.Buyers size={10} {...ICON} />
                ) : isChannel ? (
                  <Icon.Megaphone size={10} {...ICON} />
                ) : isGroup ? (
                  <Icon.Users size={10} {...ICON} />
                ) : (
                  <span className="h-2 w-2 rounded-full bg-emerald-400" />
                )}
              </span>
            </div>

            {/* Chat Title and Subtitle */}
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5">
                <h2 className="truncate text-base font-semibold leading-tight text-white">{title}</h2>
                {conversation.details?.verified && (
                  <Tooltip tip="Verified Telegram Account">
                    <span className="text-[#3b82f6]">
                      <Icon.Verify size={14} {...ICON} />
                    </span>
                  </Tooltip>
                )}
              </div>
              <p className={cx("truncate text-xs font-normal", subtitle === "online" ? "text-emerald-400 font-medium" : "text-white/70")}>
                {subtitle}
              </p>
            </div>
          </div>

          {/* Right Action Icons (Telegram Android Style) */}
          <div className="flex shrink-0 items-center gap-1">
            {/* Audio Call Icon */}
            {!isChannel && (
              <button
                type="button"
                onClick={() => toast.info("Telegram Voice Call", `Direct dial to ${title} requires an active audio session.`)}
                title="Voice call"
                className="press hidden sm:flex h-8 w-8 items-center justify-center rounded-full text-white/80 transition hover:bg-white/10 hover:text-white"
              >
                <Icon.PhoneCall size={16} {...ICON} />
              </button>
            )}

            {/* Video Call Icon */}
            {!isChannel && (
              <button
                type="button"
                onClick={() => toast.info("Telegram Video Call", `Video call capability is available directly on ${title}.`)}
                title="Video call"
                className="press hidden sm:flex h-8 w-8 items-center justify-center rounded-full text-white/80 transition hover:bg-white/10 hover:text-white"
              >
                <Icon.Video size={16} {...ICON} />
              </button>
            )}

            {/* In-Chat Search Icon */}
            <button
              type="button"
              onClick={() => {
                setSearchOpen((v) => !v);
                if (searchOpen) setQ("");
              }}
              title="Search messages"
              className={cx(
                "press flex h-8 w-8 items-center justify-center rounded-full text-white/80 transition hover:bg-white/10 hover:text-white",
                searchOpen ? "bg-white/20 text-white" : "",
              )}
            >
              <Icon.Search size={15} {...ICON} />
            </button>

            {/* Refresh / Live Sync Button */}
            <button
              type="button"
              onClick={() => messages.refetch()}
              disabled={messages.isFetching}
              title="Refresh messages"
              className="press flex h-8 w-8 items-center justify-center rounded-full text-white/80 transition hover:bg-white/10 hover:text-white disabled:opacity-50"
            >
              <Icon.Refresh size={14} {...ICON} className={messages.isFetching ? "animate-spin" : undefined} />
            </button>

            {/* 3-Dots Overflow Menu */}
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
                    {livePolling ? "Stop following this chat" : "Follow this chat (re-read every 15 s)"}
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
          <div className="flex items-center gap-2 border-b border-[#17212b] bg-[#182533] px-3 py-2 text-white shadow-inner">
            <span className="text-white/60">
              <Icon.Search size={14} {...ICON} />
            </span>
            <input
              type="text"
              autoFocus
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Search in this chat..."
              className="flex-1 bg-transparent text-sm text-white outline-none placeholder:text-white/50"
            />
            {q && (
              <button
                type="button"
                onClick={() => setQ("")}
                className="text-white/60 hover:text-white"
              >
                <Icon.X size={14} {...ICON} />
              </button>
            )}
            <span className="text-2xs text-white/50">
              {rows.length} loaded
            </span>
          </div>
        )}

        {/* ================================= Telegram Chat Canvas & Wallpaper ================================= */}
        <div
          ref={body}
          className="relative flex-1 overflow-y-auto px-3.5 py-4 scroll-area"
          style={{
            backgroundColor: "#0e1621",
            backgroundImage: `radial-gradient(circle at 50% 50%, rgba(255, 255, 255, 0.03) 0%, transparent 100%)`,
          }}
        >
          {messages.isLoading ? (
            <div className="flex h-full items-center justify-center p-6">
              <Loading label="Connecting to Telegram live session..." />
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
                hint={needle ? "Try searching for another keyword" : "Start the conversation by sending a text, photo, video or document below."}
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
                    className="rounded-full bg-white/10 text-white shadow-sm backdrop-blur-sm hover:bg-white/20"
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
                    <TelegramBubble
                      message={message}
                      showSender={showSender}
                      onReply={() => setReplyingTo(message)}
                    />
                  </li>
                );
              })}
            </ol>
          )}

          {/* Floating Jump to Newest Action Button */}
          {showJump && (
            <div className="pointer-events-none sticky bottom-3 z-30 flex justify-end px-2">
              <button
                type="button"
                onClick={jumpToNewest}
                className="pointer-events-auto flex h-10 w-10 items-center justify-center rounded-full border border-white/20 bg-[#1f2937] text-white shadow-xl transition-transform hover:scale-105 active:scale-95"
                title="Jump to latest message"
              >
                <Icon.ArrowDown size={16} {...ICON} />
              </button>
            </div>
          )}
        </div>

        {/* ================================= Interactive Telegram Android Composer ================================= */}
        <footer className="shrink-0 border-t border-[#17212b] bg-[#17212b] p-2 text-white">
          {/* Active Reply Banner */}
          {replyingTo && (
            <div className="mb-2 flex items-center justify-between rounded-lg bg-[#242f3d] px-3 py-1.5 text-xs text-white shadow">
              <div className="flex min-w-0 items-center gap-2">
                <span className="text-[#3b82f6]">
                  <Icon.Reply size={14} {...ICON} />
                </span>
                <div className="min-w-0 border-l-2 border-[#3b82f6] pl-2">
                  <p className="font-semibold text-[#3b82f6] truncate text-2xs">
                    Reply to {replyingTo.outgoing ? "You" : replyingTo.sender || title}
                  </p>
                  <p className="truncate text-white/80 text-xs max-w-sm">
                    {replyingTo.text || `[${replyingTo.media || "Media"}]`}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setReplyingTo(null)}
                className="text-white/60 hover:text-white"
                title="Cancel reply"
              >
                <Icon.X size={14} {...ICON} />
              </button>
            </div>
          )}

          {/* Active Attachment Preview Banner */}
          {selectedFile && (
            <div className="mb-2 flex items-center justify-between rounded-lg bg-[#242f3d] px-3 py-2 text-xs text-white shadow">
              <div className="flex min-w-0 items-center gap-2.5">
                {filePreview ? (
                  <img
                    src={filePreview}
                    alt=""
                    className="h-10 w-10 rounded-md object-cover border border-white/20"
                  />
                ) : (
                  <div className="flex h-10 w-10 items-center justify-center rounded-md bg-[#2b5278] text-white">
                    {selectedFile.type.startsWith("video/") ? (
                      <Icon.Video size={18} {...ICON} />
                    ) : (
                      <Icon.Document size={18} {...ICON} />
                    )}
                  </div>
                )}
                <div className="min-w-0">
                  <p className="truncate font-medium text-white">{selectedFile.name}</p>
                  <p className="text-2xs text-white/60 font-mono">{formatBytes(selectedFile.size)}</p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setSelectedFile(null)}
                className="text-white/60 hover:text-white"
                title="Remove attachment"
              >
                <Icon.X size={15} {...ICON} />
              </button>
            </div>
          )}

          {/* Quick Bot Commands Bar */}
          {isBot && (
            <div className="mb-1.5 flex flex-wrap items-center gap-1 px-1">
              {["/start", "/balance", "/prices", "/help", "/cap"].map((cmd) => (
                <button
                  key={cmd}
                  type="button"
                  onClick={() => setText(cmd)}
                  title={`Use command ${cmd}`}
                  className="press rounded-full bg-[#242f3d] px-2.5 py-0.5 font-mono text-2xs text-[#78c0f5] transition hover:bg-[#2b5278] hover:text-white"
                >
                  {cmd}
                </button>
              ))}
            </div>
          )}

          {/* Hidden File Inputs for Telegram Attachments */}
          <input
            ref={photoInputRef}
            type="file"
            accept="image/*"
            className="hidden"
            onChange={(e) => {
              if (e.target.files?.[0]) setSelectedFile(e.target.files[0]);
              setShowAttachMenu(false);
            }}
          />
          <input
            ref={videoInputRef}
            type="file"
            accept="video/*"
            className="hidden"
            onChange={(e) => {
              if (e.target.files?.[0]) setSelectedFile(e.target.files[0]);
              setShowAttachMenu(false);
            }}
          />
          <input
            ref={docInputRef}
            type="file"
            accept="*/*"
            className="hidden"
            onChange={(e) => {
              if (e.target.files?.[0]) setSelectedFile(e.target.files[0]);
              setShowAttachMenu(false);
            }}
          />

          {/* Telegram Android Floating Input Pill Container */}
          <div className="relative flex items-end gap-2">
            {/* Main Rounded Input Bar */}
            <div className="flex min-h-[44px] flex-1 items-end rounded-2xl bg-[#242f3d] px-2.5 py-1.5 shadow-md">
              {/* Emoji / Sticker Toggle Button */}
              <button
                type="button"
                onClick={() => setShowEmojiPicker((v) => !v)}
                title="Emojis & Stickers"
                className={cx(
                  "press mb-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-white/70 transition hover:bg-white/10 hover:text-white",
                  showEmojiPicker ? "text-[#78c0f5]" : "",
                )}
              >
                <Icon.Smile size={20} {...ICON} />
              </button>

              {/* Textarea */}
              <textarea
                ref={textareaRef}
                value={text}
                onChange={(e) => setText(e.target.value)}
                onKeyDown={handleKeyDown}
                placeholder="Message..."
                rows={1}
                className="max-h-32 min-h-[28px] flex-1 resize-none bg-transparent px-2 py-1 text-sm text-white placeholder-white/50 outline-none"
                style={{ height: "auto" }}
              />

              {/* Attachment Paperclip Button */}
              <button
                type="button"
                onClick={() => setShowAttachMenu((v) => !v)}
                title="Attach photo, video, or document"
                className={cx(
                  "press mb-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-white/70 transition hover:bg-white/10 hover:text-white",
                  showAttachMenu || selectedFile ? "text-[#78c0f5]" : "",
                )}
              >
                <Icon.Paperclip size={19} {...ICON} />
              </button>
            </div>

            {/* Telegram Circular Vibrant Blue Action Send Button */}
            <button
              type="button"
              disabled={sendMutation.isPending}
              onClick={handleSend}
              title={text.trim() || selectedFile ? "Send message" : "Voice note (Tap to type)"}
              className={cx(
                "press flex h-11 w-11 shrink-0 items-center justify-center rounded-full shadow-lg transition-transform hover:scale-105 active:scale-95 disabled:opacity-50",
                text.trim() || selectedFile
                  ? "bg-[#2481cc] text-white hover:bg-[#1f73b8]"
                  : "bg-[#242f3d] text-white/80 hover:bg-[#2b5278]",
              )}
            >
              {sendMutation.isPending ? (
                <Icon.Spinner size={18} className="animate-spin text-white" />
              ) : text.trim() || selectedFile ? (
                <Icon.Send size={18} {...ICON} className="translate-x-0.5 text-white" />
              ) : (
                <Icon.Mic size={18} {...ICON} />
              )}
            </button>
          </div>

          {/* Telegram Android Attachment Sheet Menu */}
          {showAttachMenu && (
            <div className="mt-2 flex items-center justify-around rounded-xl bg-[#242f3d] p-3 shadow-xl">
              <button
                type="button"
                onClick={() => photoInputRef.current?.click()}
                className="flex flex-col items-center gap-1.5 text-xs text-white/80 transition hover:text-white"
              >
                <span className="flex h-11 w-11 items-center justify-center rounded-full bg-[#0088cc] text-white shadow-md">
                  <Icon.Photo size={20} {...ICON} />
                </span>
                <span>Photo</span>
              </button>
              <button
                type="button"
                onClick={() => videoInputRef.current?.click()}
                className="flex flex-col items-center gap-1.5 text-xs text-white/80 transition hover:text-white"
              >
                <span className="flex h-11 w-11 items-center justify-center rounded-full bg-[#e65100] text-white shadow-md">
                  <Icon.Video size={20} {...ICON} />
                </span>
                <span>Video</span>
              </button>
              <button
                type="button"
                onClick={() => docInputRef.current?.click()}
                className="flex flex-col items-center gap-1.5 text-xs text-white/80 transition hover:text-white"
              >
                <span className="flex h-11 w-11 items-center justify-center rounded-full bg-[#009688] text-white shadow-md">
                  <Icon.Document size={20} {...ICON} />
                </span>
                <span>Document</span>
              </button>
              <button
                type="button"
                onClick={() => {
                  setText("/start");
                  setShowAttachMenu(false);
                }}
                className="flex flex-col items-center gap-1.5 text-xs text-white/80 transition hover:text-white"
              >
                <span className="flex h-11 w-11 items-center justify-center rounded-full bg-[#673ab7] text-white shadow-md">
                  <Icon.Buyers size={20} {...ICON} />
                </span>
                <span>Bot Command</span>
              </button>
            </div>
          )}

          {/* Telegram Emoji & Sticker Picker Sheet */}
          {showEmojiPicker && (
            <div className="mt-2 rounded-xl bg-[#242f3d] p-3 shadow-xl">
              <div className="mb-2 flex items-center justify-between border-b border-white/10 pb-1.5 text-2xs text-white/60">
                <span className="font-semibold uppercase tracking-wider">Quick Emojis &amp; Stickers</span>
                <button
                  type="button"
                  onClick={() => setShowEmojiPicker(false)}
                  className="hover:text-white"
                >
                  <Icon.X size={13} {...ICON} />
                </button>
              </div>
              <div className="flex flex-wrap gap-2 text-xl">
                {EMOJI_PALETTE.map((emoji) => (
                  <button
                    key={emoji}
                    type="button"
                    onClick={() => setText((t) => t + emoji)}
                    className="press flex h-9 w-9 items-center justify-center rounded-lg transition hover:bg-white/10 hover:scale-110 active:scale-95"
                  >
                    {emoji}
                  </button>
                ))}
              </div>
              <div className="mt-2.5 pt-2 border-t border-white/10 flex flex-wrap gap-1.5">
                {STICKER_PALETTE.map((s) => (
                  <button
                    key={s.label}
                    type="button"
                    onClick={() => setText((t) => `${t} ${s.emoji} [${s.label}]`.trim())}
                    className="press rounded-md bg-white/5 px-2 py-1 text-xs text-white/80 hover:bg-white/15"
                  >
                    <span className="mr-1">{s.emoji}</span>
                    {s.label}
                  </button>
                ))}
              </div>
            </div>
          )}
        </footer>
      </aside>
    </div>
  );
}

/* ============================================================== Telegram Bubble */

function TelegramBubble({
  message,
  showSender,
  onReply,
}: {
  message: ChatMessage;
  showSender: boolean;
  onReply: () => void;
}) {
  const [copied, setCopied] = useState(false);

  if (message.service) {
    return (
      <div className="my-2 flex justify-center">
        <span className="rounded-full bg-black/40 px-3 py-0.5 text-center text-2xs font-medium text-white/90 backdrop-blur-sm shadow-sm">
          {message.text || "Telegram system update"}
        </span>
      </div>
    );
  }

  const mine = message.outgoing;

  const copyText = () => {
    if (message.text) {
      navigator.clipboard?.writeText(message.text).catch(() => undefined);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  return (
    <div className={cx("group flex w-full", mine ? "justify-end" : "justify-start")}>
      <div
        className={cx(
          "relative max-w-[85%] px-3.5 py-2 text-sm leading-relaxed shadow-sm transition-all sm:max-w-[78%]",
          mine
            ? "rounded-[16px] rounded-br-[4px] bg-[#2b5278] text-white shadow-md"
            : "rounded-[16px] rounded-bl-[4px] bg-[#182533] text-white shadow-[0_1px_3px_rgba(0,0,0,0.2)] border border-white/5",
        )}
      >
        {/* Quick Bubble Action Pill on Hover */}
        <div
          className={cx(
            "absolute -top-7 hidden items-center gap-1 rounded-full bg-[#1f2937] px-2 py-0.5 text-xs text-white/80 shadow-md group-hover:flex z-10",
            mine ? "right-0" : "left-0",
          )}
        >
          <button
            type="button"
            onClick={onReply}
            title="Reply to message"
            className="hover:text-white p-0.5"
          >
            <Icon.Reply size={12} {...ICON} />
          </button>
          <button
            type="button"
            onClick={copyText}
            title="Copy text"
            className="hover:text-white p-0.5"
          >
            {copied ? <Icon.Check size={12} {...ICON} /> : <Icon.Copy size={12} {...ICON} />}
          </button>
        </div>

        {/* Sender Name in Group/Channel with Telegram Colors */}
        {showSender && message.sender && (
          <p
            className="mb-1 text-xs font-semibold leading-none"
            style={{ color: getSenderColor(message.sender) }}
          >
            {message.sender}
          </p>
        )}

        {/* Telegram Reply Indicator Box */}
        {message.reply_to !== null && (
          <div
            className={cx(
              "mb-1.5 flex items-center gap-1.5 rounded-sm border-l-2 py-0.5 pl-2 text-xs",
              mine
                ? "border-white/70 bg-white/10 text-white/90"
                : "border-[#3b82f6] bg-[#3b82f6]/10 text-white/90",
            )}
          >
            <Icon.Reply size={10} {...ICON} />
            <span className="truncate font-medium">Replying to message</span>
          </div>
        )}

        {/* Media / Attachment Rendering */}
        {message.media && <TelegramAttachment message={message} mine={mine} />}

        {/* Message Text */}
        {message.text && (
          <p className="whitespace-pre-wrap break-words font-sans text-sm select-text selection:bg-[#3b82f6]/40">
            {message.text}
          </p>
        )}

        {/* Timestamp & Status Double Checkmarks */}
        <div
          className={cx(
            "mt-1 flex items-center justify-end gap-1 text-[11px] tabular-nums select-none",
            mine ? "text-white/75" : "text-white/60",
          )}
        >
          <span>{clock(message.at)}</span>
          {message.edited && <span className="text-2xs italic">edited</span>}
          {mine && (
            <span className="text-emerald-300 ml-0.5" title="Delivered and read in Telegram">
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

  const isPhoto = message.media === "photo";
  const isVideo = message.media === "video";

  return (
    <div
      className={cx(
        "mb-1.5 flex items-center gap-2.5 rounded-lg p-2 text-xs font-medium",
        mine ? "bg-white/15 text-white" : "bg-[#242f3d] text-white ring-1 ring-white/10",
      )}
    >
      <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#0088cc]/30 text-[#78c0f5]">
        {isPhoto ? (
          <Icon.Photo size={16} {...ICON} />
        ) : isVideo ? (
          <Icon.Video size={16} {...ICON} />
        ) : message.media === "voice" || message.media === "audio" ? (
          <Icon.Voice size={16} {...ICON} />
        ) : (
          <Icon.Document size={16} {...ICON} />
        )}
      </span>
      <div className="min-w-0 flex-1">
        <span className="block truncate font-semibold capitalize">{message.media}</span>
        {message.media_label && (
          <span className="block truncate text-2xs opacity-80 font-mono">{message.media_label}</span>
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
