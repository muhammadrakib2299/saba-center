/**
 * The bell, and what is behind it.
 *
 * One feed for everything currently asking for a person, ordered worst first. It is built
 * from facts the system already established — nothing here decides anything new — and every
 * item names the screen that can act on it. A notification you cannot act on is a worry
 * with no exit, and the operator learns to ignore the bell.
 *
 * Read state lives in this browser, not in the database. Which of these someone has already
 * glanced at is a per-person convenience, not a fact about the business worth writing to an
 * append-only log. It is keyed by `key:count`, so a notice that grows — three flagged
 * offers becoming five — comes back unread, which is the behaviour you want.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import type { Notice } from "../api/client";
import { cx } from "./cx";
import * as Icon from "./icons";
import { ICON } from "./icons";
import { Button, Dropdown, EmptyState, RelativeTime } from "./ui";

const READ_KEY = "tgsell.notifications.read";

function readSet(): Set<string> {
  try {
    return new Set(JSON.parse(localStorage.getItem(READ_KEY) ?? "[]") as string[]);
  } catch {
    return new Set();
  }
}

function writeSet(values: Set<string>) {
  try {
    // Only the last 200 stamps are worth keeping; the rest can never match again.
    localStorage.setItem(READ_KEY, JSON.stringify([...values].slice(-200)));
  } catch {
    // A forgotten read-marker is a trivial loss; refusing to work is not.
  }
}

/** `key:count` — a notice that grew is a new notice. */
const stamp = (notice: Notice) => `${notice.key}:${notice.count}`;

/** Every `useNotifications()` in the tree shares one read-set.
 *
 * It used to be per-hook `useState`, and the bell and the status bar each hold their own
 * instance — so "Mark all read" in the bell updated the bell and the footer kept its count
 * until a reload. A subscriber list is the smallest thing that keeps them honest without
 * dragging in a store.
 */
const readListeners = new Set<(next: Set<string>) => void>();

function publishRead(next: Set<string>): void {
  writeSet(next);
  readListeners.forEach((listen) => listen(next));
}

export function useNotifications() {
  const query = useQuery({
    queryKey: ["notifications"],
    queryFn: api.notifications,
    refetchInterval: 60_000,
  });
  const [read, setRead] = useState<Set<string>>(readSet);

  useEffect(() => {
    const listener = (next: Set<string>) => setRead(new Set(next));
    readListeners.add(listener);
    return () => {
      readListeners.delete(listener);
    };
  }, []);

  const notices = query.data ?? [];
  const unread = notices.filter((notice) => !read.has(stamp(notice)));

  const markAllRead = useCallback(() => {
    const next = new Set(readSet());
    notices.forEach((notice) => next.add(stamp(notice)));
    publishRead(next);
  }, [notices]);

  const markRead = useCallback((notice: Notice) => {
    const next = new Set(readSet());
    next.add(stamp(notice));
    publishRead(next);
  }, []);

  return {
    notices,
    unread,
    critical: unread.filter((notice) => notice.severity === "critical").length,
    isLoading: query.isLoading,
    refetch: query.refetch,
    markAllRead,
    markRead,
    isRead: (notice: Notice) => read.has(stamp(notice)),
  };
}

const SEVERITY: Record<Notice["severity"], { tone: string; dot: string; Icon: typeof Icon.Alert }> =
  {
    critical: { tone: "text-bad", dot: "bg-bad", Icon: Icon.Critical },
    warning: { tone: "text-warn", dot: "bg-warn", Icon: Icon.Alert },
    info: { tone: "text-accent", dot: "bg-accent", Icon: Icon.Info },
  };

export function NotificationBell({
  side = "bottom",
  align = "right",
}: {
  side?: "top" | "bottom";
  align?: "left" | "right";
}) {
  const navigate = useNavigate();
  const { notices, unread, critical, isLoading, markAllRead, markRead, isRead } =
    useNotifications();

  const count = unread.length;
  const label = useMemo(
    () =>
      count === 0
        ? "Notifications — nothing needs you"
        : `${count} notification${count === 1 ? "" : "s"}${critical ? `, ${critical} critical` : ""}`,
    [count, critical],
  );

  return (
    <Dropdown
      align={align}
      side={side}
      width={360}
      trigger={({ open, toggle }) => (
        <button
          type="button"
          onClick={toggle}
          title={label}
          aria-label={label}
          data-tour="bell"
          className={cx(
            "press relative inline-flex h-[30px] w-[30px] items-center justify-center rounded-[6px]",
            open ? "bg-accent-soft text-accent" : "text-muted hover:bg-sunken hover:text-ink",
          )}
        >
          <Icon.Bell size={16} {...ICON} />
          {count > 0 && (
            <span
              className={cx(
                "absolute -right-0.5 -top-0.5 flex h-[15px] min-w-[15px] items-center justify-center rounded-full px-[3px] font-mono text-[9px] font-semibold",
                critical ? "bg-bad text-bad-ink" : "bg-accent text-accent-ink",
              )}
            >
              {count > 9 ? "9+" : count}
            </span>
          )}
          {critical > 0 && (
            <span
              className={cx("ping-ring absolute -right-0.5 -top-0.5 h-[15px] w-[15px] rounded-full", "text-bad")}
              aria-hidden="true"
            />
          )}
        </button>
      )}
    >
      {(close) => (
        <>
          <div className="flex items-center justify-between border-b border-line px-3 py-2">
            <span className="text-[12.5px] font-semibold text-ink">
              Notifications
              {count > 0 && <span className="ml-1.5 font-normal text-muted">{count} new</span>}
            </span>
            {count > 0 && (
              <Button variant="ghost" size="sm" onClick={markAllRead}>
                <Icon.CheckCheck size={12} {...ICON} />
                Mark all read
              </Button>
            )}
          </div>

          <div className="scroll-area max-h-[420px]">
            {isLoading ? (
              <div className="space-y-2 p-3">
                {[0, 1, 2].map((index) => (
                  <div key={index} className="h-9 rounded shimmer" />
                ))}
              </div>
            ) : notices.length === 0 ? (
              <EmptyState
                title="Nothing needs you"
                hint="No flagged offers, no stale prices, no dead exits, no quarantine."
                icon={<Icon.Ok size={16} {...ICON} />}
                compact
              />
            ) : (
              <ul>
                {notices.map((notice) => {
                  const seen = isRead(notice);
                  const style = SEVERITY[notice.severity];
                  return (
                    <li key={notice.key}>
                      <button
                        type="button"
                        onClick={() => {
                          markRead(notice);
                          navigate(notice.to);
                          close();
                        }}
                        className={cx(
                          "press flex w-full items-start gap-2.5 border-b border-line px-3 py-2.5 text-left last:border-0 hover:bg-sunken",
                          seen && "opacity-60",
                        )}
                      >
                        <span className={cx("mt-[3px] shrink-0", style.tone)}>
                          <style.Icon size={14} {...ICON} />
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className="flex items-center gap-1.5">
                            <span className="truncate text-[12.5px] font-medium text-ink">
                              {notice.title}
                            </span>
                            {!seen && (
                              <span className={cx("h-[6px] w-[6px] shrink-0 rounded-full", style.dot)} />
                            )}
                          </span>
                          <span className="mt-0.5 block text-[11px] leading-snug text-muted">
                            {notice.detail}
                          </span>
                          {notice.at && (
                            <span className="mt-0.5 block text-[10.5px] text-faint">
                              <RelativeTime value={notice.at} />
                            </span>
                          )}
                        </span>
                        <Icon.ChevronRight
                          size={13}
                          {...ICON}
                          className="mt-[3px] shrink-0 text-faint"
                        />
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          <div className="border-t border-line bg-sunken px-3 py-1.5 text-[10.5px] text-muted">
            Rebuilt every minute from what the system already knows.
          </div>
        </>
      )}
    </Dropdown>
  );
}
