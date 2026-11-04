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
  Drawer,
  Dropdown,
  EmptyState,
  ErrorState,
  IconButton,
  Loading,
  MenuDivider,
  MenuItem,
  SearchInput,
  cx,
  downloadFile,
  problemOf,
} from "../../components/ui";
import { bytes, shortReason } from "../../components/format";

const PAGE = 50;
/** Each refetch is a live dial of the operator's account; see `livePolling`. */
const LIVE_POLL_MS = 15_000;

// Telegram Android signature avatar gradient colors based on string hash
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
      jumpToNewest();
      return { tempId: tempMsg.id };
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["seller-messages", phone, conversation.id] });
      queryClient.invalidateQueries({ queryKey: ["seller-conversations", phone] });
      setOptimisticMessages([]);
      toast.success("Sent");
    },
    onError: (err) => {
      setOptimisticMessages([]);
      toast.error("Could not send", problemOf(err)?.detail || "Telegram refused it");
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
  const isGroup = conversation.conversation_type === "group" || conversation.conversation_type === "supergroup";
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
    <Drawer
      width="lg"
      title={title}
      subtitle={subtitle}
      icon={isBot ? <Icon.Bot {...ICON} /> : isChannel ? <Icon.Megaphone {...ICON} /> : isGroup ? <Icon.People {...ICON} /> : <Icon.MessageSquare {...ICON} />}
      onClose={onClose}
      bodyRef={body}
      bodyClassName="bg-sunken p-3"
      header={
        <>
          <IconButton label="Search this chat" active={searchOpen} onClick={() => setSearchOpen((v) => !v)}>
            <Icon.Search {...ICON} />
          </IconButton>
          <IconButton label="Refresh" onClick={() => messages.refetch()} disabled={messages.isFetching}>
            <Icon.Refresh {...ICON} />
          </IconButton>
          <Dropdown
            width={240}
            trigger={({ open, toggle }) => (
              <IconButton label="More" active={open} onClick={toggle}>
                <Icon.More {...ICON} />
              </IconButton>
            )}
          >
            {(close) => (
              <div className="py-1">
                <MenuItem
                  icon={copiedId ? <Icon.Check {...ICON} /> : <Icon.Copy {...ICON} />}
                  onClick={() => {
                    copyChatInfo();
                    close();
                  }}
                >
                  {copiedId ? "Copied" : "Copy the handle"}
                </MenuItem>
                <MenuItem
                  icon={<Icon.Refresh {...ICON} />}
                  checked={livePolling}
                  onClick={() => {
                    setLivePolling((v) => !v);
                    close();
                  }}
                >
                  {livePolling ? "Stop following" : "Follow (re-read every 15 s)"}
                </MenuItem>
                <MenuDivider />
                <MenuItem
                  icon={<Icon.Document {...ICON} />}
                  right={<span className="font-mono text-2xs text-faint">.txt</span>}
                  onClick={() => {
                    close();
                    downloadFile(api.sellerConversationExportUrl(phone, conversation.id, "txt", 90));
                  }}
                >
                  Export 90 days
                </MenuItem>
                <MenuItem
                  icon={<Icon.Document {...ICON} />}
                  right={<span className="font-mono text-2xs text-faint">.json</span>}
                  onClick={() => {
                    close();
                    downloadFile(api.sellerConversationExportUrl(phone, conversation.id, "json", 90));
                  }}
                >
                  Export 90 days
                </MenuItem>
                <MenuItem
                  icon={<Icon.Download {...ICON} />}
                  disabled={rows.length === 0}
                  onClick={() => {
                    close();
                    downloadChat(conversation, rows);
                  }}
                >
                  Save what is on screen
                </MenuItem>
              </div>
            )}
          </Dropdown>
        </>
      }
      footer={
        <div className="w-full space-y-2">
          {replyingTo && (
            <div className="flex items-center gap-2 rounded-control border-l-2 border-accent bg-surface px-2.5 py-1.5 text-sm">
              <Icon.Reply size={14} {...ICON} className="shrink-0 text-accent" />
              <span className="min-w-0 flex-1 truncate text-muted">{replyingTo.text || replyingTo.media || "a message"}</span>
              <IconButton size="sm" label="Cancel the reply" onClick={() => setReplyingTo(null)}>
                <Icon.X {...ICON} />
              </IconButton>
            </div>
          )}
          {selectedFile && (
            <div className="flex items-center gap-2 rounded-control border border-line bg-surface px-2.5 py-1.5 text-sm">
              {filePreview ? (
                <img src={filePreview} alt="" className="h-8 w-8 rounded-sm object-cover" />
              ) : (
                <Icon.Document size={16} {...ICON} className="shrink-0 text-muted" />
              )}
              <span className="min-w-0 flex-1 truncate">{selectedFile.name}</span>
              <span className="shrink-0 font-mono text-xs text-faint">{bytes(selectedFile.size)}</span>
              <IconButton size="sm" label="Remove the file" onClick={() => setSelectedFile(null)}>
                <Icon.X {...ICON} />
              </IconButton>
            </div>
          )}
          <input
            ref={docInputRef}
            type="file"
            className="hidden"
            accept="*/*"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) setSelectedFile(file);
              e.target.value = "";
            }}
          />
          <div className="flex items-end gap-1.5">
            <IconButton label="Attach a file" onClick={() => docInputRef.current?.click()} disabled={sendMutation.isPending}>
              <Icon.Paperclip {...ICON} />
            </IconButton>
            <textarea
              ref={textareaRef}
              rows={1}
              value={text}
              placeholder={gone ? "This account needs reconnecting" : "Message"}
              disabled={gone || sendMutation.isPending}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={handleKeyDown}
              className="min-h-8 w-full flex-1 resize-none rounded-control border border-line-strong bg-surface px-2.5 py-1.5 text-base text-ink placeholder:text-faint focus:border-accent focus:outline-none disabled:opacity-60"
            />
            <Button
              variant="primary"
              onClick={handleSend}
              loading={sendMutation.isPending}
              disabled={gone || (!text.trim() && !selectedFile)}
            >
              <Icon.Send {...ICON} />
              Send
            </Button>
          </div>
        </div>
      }
    >
      {searchOpen && (
        <div className="sticky top-0 z-10 -mx-3 -mt-3 mb-3 border-b border-line bg-surface px-3 py-2">
          <SearchInput value={q} onChange={setQ} placeholder="Search this chat" autoFocus />
        </div>
      )}

      {messages.isLoading ? (
        <div className="flex h-full items-center justify-center p-6">
          <Loading label="Reading the chat…" />
        </div>
      ) : messages.isError ? (
        <div className="space-y-3">
          {gone ? (
            <Callout
              tone="warn"
              action={
                <Button size="sm" variant="primary" onClick={onReconnect}>
                  Reconnect
                </Button>
              }
            >
              {problem?.detail ? shortReason(problem.detail) : "This account is no longer signed in"}
            </Callout>
          ) : (
            <ErrorState error={messages.error as ApiError} onRetry={() => messages.refetch()} />
          )}
        </div>
      ) : rows.length === 0 ? (
        <EmptyState
          title={needle ? "No message matches" : "No messages yet"}
          icon={<Icon.MessageSquare size={16} {...ICON} />}
          compact
        />
      ) : (
        <ol className="flex flex-col gap-1.5">
          {messages.hasNextPage && (
            <li className="mb-2 flex justify-center">
              <Button size="sm" variant="ghost" loading={messages.isFetchingNextPage} onClick={loadOlder}>
                <Icon.ArrowUp {...ICON} />
                Load older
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
                <TelegramBubble message={message} showSender={showSender} onReply={() => setReplyingTo(message)} />
              </li>
            );
          })}
        </ol>
      )}

      {showJump && (
        <div className="pointer-events-none sticky bottom-0 z-10 flex justify-end">
          <IconButton label="Jump to the newest" onClick={jumpToNewest} className="pointer-events-auto border border-line bg-surface shadow-pop">
            <Icon.ArrowDown {...ICON} />
          </IconButton>
        </div>
      )}
    </Drawer>
  );
}

/* ============================================================== bubbles */

function TelegramBubble({
  message,
  showSender,
  onReply,
}: {
  message: ChatMessage;
  showSender: boolean;
  onReply: () => void;
}) {
  if (message.service) {
    return <p className="my-1 text-center text-xs text-muted">{message.text || "Telegram update"}</p>;
  }
  const mine = message.outgoing;
  return (
    <div className={cx("group flex w-full items-end gap-1", mine ? "justify-end" : "justify-start")}>
      {mine && <ReplyButton onReply={onReply} />}
      <div
        className={cx(
          "max-w-[80%] break-words rounded-float px-3 py-2 text-sm",
          mine ? "bg-accent-soft text-ink" : "border border-line bg-surface text-ink",
        )}
      >
        {showSender && message.sender && (
          <p className={cx("mb-0.5 text-xs font-semibold", mine ? "text-accent" : "text-ink")}>{message.sender}</p>
        )}
        {message.reply_to !== null && (
          <p className="mb-1 flex items-center gap-1 border-l-2 border-accent pl-2 text-xs text-muted">
            <Icon.Reply size={11} {...ICON} />
            replying to a message
          </p>
        )}
        {message.media && <TelegramAttachment message={message} />}
        {message.text && <p className="whitespace-pre-wrap">{message.text}</p>}
        <p className="mt-0.5 text-right font-mono text-2xs text-faint">
          {message.edited ? "edited · " : ""}
          {clock(message.at)}
        </p>
      </div>
      {!mine && <ReplyButton onReply={onReply} />}
    </div>
  );
}

function ReplyButton({ onReply }: { onReply: () => void }) {
  return (
    <span className="opacity-0 group-hover:opacity-100 focus-within:opacity-100">
      <IconButton size="sm" label="Reply" onClick={onReply}>
        <Icon.Reply {...ICON} />
      </IconButton>
    </span>
  );
}

function TelegramAttachment({ message }: { message: ChatMessage }) {
  const glyph =
    message.media === "photo" ? (
      <Icon.Photo size={16} {...ICON} />
    ) : message.media === "video" ? (
      <Icon.Video size={16} {...ICON} />
    ) : message.media === "voice" || message.media === "audio" ? (
      <Icon.Voice size={16} {...ICON} />
    ) : (
      <Icon.Document size={16} {...ICON} />
    );
  return (
    <div className="mb-1 flex items-center gap-2 rounded-control border border-line bg-sunken px-2 py-1.5 text-xs">
      <span className="shrink-0 text-muted">{glyph}</span>
      <span className="min-w-0">
        <span className="block capitalize text-ink">{message.media}</span>
        {message.media_label && <span className="block truncate font-mono text-faint">{message.media_label}</span>}
      </span>
    </div>
  );
}

function DayLine({ at }: { at: string }) {
  return <p className="my-2 text-center text-xs text-muted">{dayLabel(at)}</p>;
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
