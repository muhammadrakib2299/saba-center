/**
 * One conversation, read live from Telegram.
 *
 * Nothing here comes from the database and nothing goes back to it. Each page is one request
 * through the connected account, shown, and dropped from memory when the drawer closes
 * (`gcTime: 0`). That is the entire privacy story, which is why the only sentence of
 * explanation on the screen is the one line at the bottom.
 *
 * It reads like Telegram because that is what the operator is used to: own messages on the
 * right, everyone else on the left, a name above a stranger's message in a group, a date
 * between days, and an attachment shown as what it is rather than as its bytes.
 */

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useInfiniteQuery } from "@tanstack/react-query";

import { api, ApiError } from "../../api/client";
import type { AccountConversation, ChatMessage } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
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
import { Tooltip } from "../../components/tooltip";

const PAGE = 50;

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
  useEffect(() => {
    const timer = setTimeout(() => setNeedle(q.trim()), 300);
    return () => clearTimeout(timer);
  }, [q]);

  const messages = useInfiniteQuery({
    queryKey: ["seller-messages", phone, conversation.id, needle],
    queryFn: ({ pageParam }) =>
      api.sellerConversationMessages(phone, conversation.id, {
        limit: PAGE,
        before: pageParam,
        q: needle || undefined,
      }),
    initialPageParam: undefined as number | undefined,
    // Pages arrive newest first, so the oldest id on the last page is where "older" starts.
    getNextPageParam: (last) =>
      last.has_more && last.items.length ? last.items[last.items.length - 1].id : undefined,
    staleTime: 0,
    gcTime: 0,
    retry: false,
  });

  // Oldest at the top, newest at the bottom — the order a person reads a chat in.
  const rows = (messages.data?.pages ?? []).flatMap((page) => page.items).reverse();

  const body = useRef<HTMLDivElement>(null);
  const pinnedToBottom = useRef(true);
  const heightBefore = useRef(0);

  // Open at the bottom, like a chat. While older pages load in above, hold the reader's
  // place instead of letting the list jump under them.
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

  // Jump-to-newest: watch how far the reader has scrolled up, and re-pin to the bottom the
  // moment they return to it — so an incoming page still lands them on the newest message.
  const [showJump, setShowJump] = useState(false);
  useEffect(() => {
    const box = body.current;
    if (!box) return;
    const onScroll = () => {
      const fromBottom = box.scrollHeight - box.scrollTop - box.clientHeight;
      const nearBottom = fromBottom < 120;
      pinnedToBottom.current = nearBottom;
      setShowJump(!nearBottom && box.scrollHeight > box.clientHeight + 240);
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

  const kindIcon =
    conversation.conversation_type === "bot" ? (
      <Icon.Buyers size={15} {...ICON} />
    ) : conversation.conversation_type === "channel" ? (
      <Icon.Megaphone size={15} {...ICON} />
    ) : conversation.conversation_type === "person" ? (
      <Icon.Users size={15} {...ICON} />
    ) : (
      <Icon.MessageSquare size={15} {...ICON} />
    );

  const grouped =
    conversation.conversation_type !== "person" && conversation.conversation_type !== "bot";

  const subtitle = conversation.username ? `@${conversation.username}` : null;

  const problem = messages.isError ? problemOf(messages.error) : null;
  const gone = problem?.code === "resource.conflict";

  return (
    <Drawer
      title={conversation.title || (conversation.username ? `@${conversation.username}` : "Chat")}
      subtitle={subtitle}
      icon={kindIcon}
      onClose={onClose}
      width="max-w-3xl"
      bodyRef={body}
      bodyClassName="p-0"
      header={
        <>
          {/* The download reads the chat's history live, on the server, back to the window
              chosen here — not the page on screen, which is all the old icon could save. */}
          <Dropdown
            width={276}
            trigger={({ open, toggle }) => (
              <IconButton label="Download this chat" active={open} onClick={toggle}>
                <Icon.Download size={14} {...ICON} />
              </IconButton>
            )}
          >
            {(close) => (
              <div className="py-1">
                <p className="px-3 pb-1.5 pt-1 text-xs leading-snug text-faint">
                  Read live from Telegram, built on the server, kept nowhere. A busy chat takes
                  a moment.
                </p>
                <MenuItem
                  icon={<Icon.Document size={13} {...ICON} />}
                  right={<span className="font-mono text-xs text-faint">.txt</span>}
                  onClick={() => { close(); downloadFile(api.sellerConversationExportUrl(phone, conversation.id, "txt", 90)); }}
                >
                  Last 90 days — text
                </MenuItem>
                <MenuItem
                  icon={<Icon.Document size={13} {...ICON} />}
                  right={<span className="font-mono text-xs text-faint">.json</span>}
                  onClick={() => { close(); downloadFile(api.sellerConversationExportUrl(phone, conversation.id, "json", 90)); }}
                >
                  Last 90 days — JSON
                </MenuItem>
                <MenuItem
                  icon={<Icon.Calendar size={13} {...ICON} />}
                  right={<span className="font-mono text-xs text-faint">.txt</span>}
                  onClick={() => { close(); downloadFile(api.sellerConversationExportUrl(phone, conversation.id, "txt", 365)); }}
                >
                  Last year — text
                </MenuItem>
                <MenuDivider />
                <MenuItem
                  icon={<Icon.Download size={13} {...ICON} />}
                  right={<span className="font-mono text-xs text-faint">.txt</span>}
                  disabled={rows.length === 0}
                  onClick={() => { close(); downloadChat(conversation, rows); }}
                >
                  Only what is on screen — text
                </MenuItem>
              </div>
            )}
          </Dropdown>
          <IconButton label="Reload" onClick={() => messages.refetch()} disabled={messages.isFetching}>
            <Icon.Refresh size={14} {...ICON} className={messages.isFetching ? "animate-spin" : undefined} />
          </IconButton>
        </>
      }
    >
      <div className="sticky top-0 z-10 border-b border-line bg-surface px-3 py-2">
        <SearchInput value={q} onChange={setQ} placeholder="Search messages" className="w-full" />
      </div>
      <ChatMeta conversation={conversation} />

      {messages.isLoading ? (
        <div className="p-6">
          <Loading label="Reading messages" />
        </div>
      ) : messages.isError ? (
        <div className="space-y-3 p-4">
          {gone ? (
            <Callout tone="warn" icon={<Icon.Alert size={14} {...ICON} />}>
              {problem?.detail ?? "This account is no longer signed in."}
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
        <div className="p-4">
          <EmptyState
            title={needle ? "No message matches" : "No messages"}
            icon={<Icon.MessageSquare size={16} {...ICON} />}
            compact
          />
        </div>
      ) : (
        <ol className="flex flex-col gap-1 px-4 py-3">
          {messages.hasNextPage && (
            <li className="mb-2 flex justify-center">
              <Button size="sm" variant="ghost" loading={messages.isFetchingNextPage} onClick={loadOlder}>
                <Icon.ArrowUp size={12} {...ICON} />
                Older messages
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
                <Bubble message={message} showSender={showSender} />
              </li>
            );
          })}
        </ol>
      )}

      {showJump && (
        <div className="pointer-events-none sticky bottom-12 z-20 flex justify-center px-3">
          <button
            type="button"
            onClick={jumpToNewest}
            className="pointer-events-auto flex items-center gap-1 rounded-full border border-line bg-surface px-3 py-1.5 text-xs font-medium text-muted shadow-lg transition hover:text-ink"
          >
            <Icon.ArrowDown size={12} {...ICON} />
            Jump to newest
          </button>
        </div>
      )}

      <p className="sticky bottom-0 border-t border-line bg-surface px-4 py-1.5 text-center text-xs text-faint">
        Read live from Telegram. Nothing is saved.
      </p>
    </Drawer>
  );
}

/* ================================================================= download */

/** Save the loaded messages as a readable text file — what is on screen, and only that. The
 *  menu's other entries read the chat's last 90 days (or a year) live on the server through
 *  `sellerConversationExportUrl`, in this same layout; this one reads nothing new, so it also
 *  works as the way to keep a search result, and works when Telegram is not answering. */
function downloadChat(conversation: AccountConversation, rows: ChatMessage[]): void {
  const title = conversation.title || (conversation.username ? `@${conversation.username}` : "chat");
  const header = [
    title,
    conversation.username ? `@${conversation.username}` : "",
    `type: ${conversation.conversation_type}`,
    `${rows.length} messages · read live from Telegram, nothing stored`,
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

/* ============================================================== chat header */

/** The extra per-chat facts the operator asked to see: what kind of chat it is, how many
 *  people, anything unread at scan time, when it last stirred, and the pinned/archived flags.
 *  Everything here is from the scan snapshot already in hand — it reads nothing new. */
function ChatMeta({ conversation }: { conversation: AccountConversation }) {
  const pills: { label: string; tone?: "accent" | "bad" }[] = [{ label: conversation.conversation_type }];
  if (conversation.member_count != null)
    pills.push({ label: `${conversation.member_count.toLocaleString()} members` });
  if (conversation.unread_count)
    pills.push({ label: `${conversation.unread_count.toLocaleString()} unread`, tone: "accent" });
  if (conversation.last_activity_at)
    pills.push({ label: `active ${dayLabel(conversation.last_activity_at)}` });
  if (conversation.is_pinned) pills.push({ label: "pinned" });
  if (conversation.is_archived) pills.push({ label: "archived" });
  // What the scan kept beyond the counts (rows from before 2026-08-31 have none of it).
  const detail = conversation.details;
  if (detail) {
    if (detail.verified) pills.push({ label: "verified", tone: "accent" });
    if (detail.is_premium) pills.push({ label: "premium" });
    if (detail.scam) pills.push({ label: "scam", tone: "bad" });
    if (detail.fake) pills.push({ label: "fake", tone: "bad" });
    if (detail.restricted) pills.push({ label: "restricted", tone: "bad" });
    if (detail.is_creator) pills.push({ label: "created by you" });
    else if (detail.is_admin) pills.push({ label: "you are admin" });
    if (detail.mute_until && new Date(detail.mute_until) > new Date()) pills.push({ label: "muted" });
    if (detail.last_seen) pills.push({ label: lastSeen(detail.last_seen) });
  }
  return (
    <div className="flex flex-wrap items-center gap-1.5 border-b border-line bg-sunken/40 px-3 py-2">
      {pills.map((pill, index) => (
        <span
          key={index}
          className={cx(
            "rounded-full px-2 py-0.5 text-xs font-medium capitalize",
            pill.tone === "accent"
              ? "bg-accent/12 text-accent"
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

/** A person's presence, from the port's vocabulary or an ISO moment, as one short pill. */
function lastSeen(value: string): string {
  const words: Record<string, string> = {
    online: "online",
    recently: "last seen recently",
    within_week: "last seen within a week",
    within_month: "last seen within a month",
  };
  if (words[value]) return words[value];
  const day = dayLabel(value);
  return day ? `last seen ${day.toLowerCase()}` : "";
}

/* ================================================================== bubbles */

function Bubble({ message, showSender }: { message: ChatMessage; showSender: boolean }) {
  if (message.service) {
    return (
      <p className="my-1.5 text-center text-xs text-faint">
        {message.text || "system message"}
      </p>
    );
  }
  const mine = message.outgoing;
  return (
    <div className={cx("flex", mine ? "justify-end" : "justify-start")}>
      <div
        className={cx(
          "max-w-[80%] rounded-[16px] px-3.5 py-2 text-base leading-relaxed shadow-sm",
          mine
            ? "rounded-br-[5px] bg-accent text-accent-ink"
            : "rounded-bl-[5px] bg-sunken text-ink ring-1 ring-line/70",
        )}
      >
        {showSender && (
          <p className="mb-0.5 text-xs font-semibold text-accent">{message.sender}</p>
        )}
        {message.reply_to !== null && (
          <p className={cx("mb-0.5 flex items-center gap-1 text-xs", mine ? "opacity-80" : "text-faint")}>
            <Icon.Reply size={10} {...ICON} />
            reply
          </p>
        )}
        {message.media && <Attachment message={message} mine={mine} />}
        {message.text && (
          <p className="whitespace-pre-wrap break-words">{message.text}</p>
        )}
        <p className={cx("mt-0.5 text-right text-2xs tabular-nums", mine ? "opacity-75" : "text-faint")}>
          {clock(message.at)}
          {message.edited ? " · edited" : ""}
        </p>
      </div>
    </div>
  );
}

const MEDIA: Record<string, { icon: typeof Icon.Photo; label: string }> = {
  photo: { icon: Icon.Photo, label: "Photo" },
  video: { icon: Icon.Video, label: "Video" },
  video_note: { icon: Icon.Video, label: "Video message" },
  voice: { icon: Icon.Voice, label: "Voice message" },
  audio: { icon: Icon.Voice, label: "Audio" },
  file: { icon: Icon.File, label: "File" },
  contact: { icon: Icon.Contact, label: "Contact" },
  location: { icon: Icon.Location, label: "Location" },
  poll: { icon: Icon.ListChecks, label: "Poll" },
  other: { icon: Icon.File, label: "Attachment" },
};

function Attachment({ message, mine }: { message: ChatMessage; mine: boolean }) {
  if (message.media === "sticker") {
    return (
      <Tooltip tip="Sticker">
        <p className="mb-0.5 text-3xl leading-none">
          {message.media_label || <Icon.Sticker size={24} {...ICON} />}
        </p>
      </Tooltip>
    );
  }
  const kind = MEDIA[message.media] ?? MEDIA.other;
  const Glyph = kind.icon;
  return (
    <p
      className={cx(
        "mb-1 inline-flex max-w-full items-center gap-1.5 rounded-[6px] px-2 py-1 text-sm font-medium",
        mine ? "bg-white/15" : "bg-surface ring-1 ring-line",
      )}
    >
      <Glyph size={12} {...ICON} className="shrink-0" />
      <span className="truncate">{message.media_label || kind.label}</span>
    </p>
  );
}

function DayLine({ at }: { at: string }) {
  return (
    <p className="my-2 flex items-center gap-2 text-xs text-faint">
      <span className="h-px flex-1 bg-line" />
      {dayLabel(at)}
      <span className="h-px flex-1 bg-line" />
    </p>
  );
}

/* ===================================================================== time */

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
