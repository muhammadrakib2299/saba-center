/**
 * The bell, and what is behind it.
 *
 * Two kinds of item since D65 (§170), and the bell treats them differently:
 *
 * * **News** — what happened in the last two days: a run finished, a buyer refused two
 *   accounts, TG-LioN credited $3.40, an import took in fourteen. Each has a time and a
 *   stable key, so reading it once is reading it. This is what the bell is for, and what the
 *   badge counts.
 * * **Standing states** — what is in the way: fifty-nine numbers in quarantine, thirteen dead
 *   tasks, six unread replies. True until fixed, and fixed on their own pages. Listed under
 *   the news, one quiet line each, and never counted as new: a count that climbs from 59 to
 *   60 on every import is the same worry with a new number, not news. A *critical* state is
 *   the exception — counted, ringed and drawn in full, because a door left open is news every
 *   time you look. An *info* state (money inside its window) is the Dashboard's and does not
 *   appear here at all.
 *
 * It used to list every state, always, and mark each one new whenever its count moved. The
 * operator opened it to five permanent worries and "3 new" every hour, and asked why.
 *
 * Read state lives in this browser, not in the database. Which of these someone has already
 * glanced at is a per-person convenience, not a fact about the business worth writing to an
 * append-only log. It is keyed by `key:count`, so a critical state that grows — two accounts
 * held becoming three — comes back unread, which is the behaviour you want.
 *
 * **One exception (§259): a price cut.** Its notice names the alerts under it (`alert_ids`),
 * and reading it acknowledges them on the server — nothing else on any screen can close one,
 * and a cut the price has since recovered from closes itself there too.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../api/client";
import type { Notice } from "../api/client";
import { cx } from "./cx";
import * as Icon from "./icons";
import { ICON } from "./icons";
import { Button, Dropdown, EmptyState, RelativeTime } from "./ui";
import { Tooltip } from "./tooltip";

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

const isNews = (notice: Notice) => notice.kind === "event";
/** What the bell lists at all: the news, and a state worth a person. An info state is the
 *  Dashboard's. */
const shown = (notice: Notice) => isNews(notice) || notice.severity !== "info";
/** What the badge counts: the news, and a critical state. A warning that stands for weeks
 *  is not new, however often its number moves. */
const countsAsNew = (notice: Notice) => isNews(notice) || notice.severity === "critical";

/** Every `useNotifications()` in the tree shares one read-set.
 *
 * It used to be per-hook `useState`, and two instances each held their own — so "Mark all
 * read" in one updated it and the other kept its count until a reload. A subscriber list is
 * the smallest thing that keeps them honest without dragging in a store.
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
  const queryClient = useQueryClient();

  useEffect(() => {
    const listener = (next: Set<string>) => setRead(new Set(next));
    readListeners.add(listener);
    return () => {
      readListeners.delete(listener);
    };
  }, []);

  const notices = query.data ?? [];
  const news = notices.filter(isNews);
  const standing = notices.filter((notice) => !isNews(notice) && notice.severity !== "info");
  const unread = notices.filter(
    (notice) => shown(notice) && countsAsNew(notice) && !read.has(stamp(notice)),
  );

  /* The one kind of notice whose *read* is a fact (§259). Read state stays in this browser for
     everything else (D65), but a price cut has an alert under it that nothing on any screen
     could close — so the bell's own *A buyer cut its price* stood for days after it had been
     read, and so did the alert a scheduled plan's guard reads. Reading the notice acknowledges
     what it stands for. A role that may not (it needs `sell.run`) keeps the read here, as
     before, and is told nothing: marking a notice read is not an act worth an error. */
  const acknowledge = useCallback(
    (read: Notice[]) => {
      const ids = [...new Set(read.flatMap((notice) => notice.alert_ids ?? []))];
      if (!ids.length) return;
      api.acknowledgeAlerts(ids).then(
        () => queryClient.invalidateQueries({ queryKey: ["notifications"] }),
        () => undefined,
      );
    },
    [queryClient],
  );

  const markAllRead = useCallback(() => {
    const next = new Set(readSet());
    const marked = notices.filter(shown);
    marked.forEach((notice) => next.add(stamp(notice)));
    publishRead(next);
    acknowledge(marked);
  }, [notices, acknowledge]);

  const markRead = useCallback(
    (notice: Notice) => {
      const next = new Set(readSet());
      next.add(stamp(notice));
      publishRead(next);
      acknowledge([notice]);
    },
    [acknowledge],
  );

  return {
    notices,
    news,
    standing,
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

function SectionLabel({ children }: { children: string }) {
  return (
    <div className="sticky top-0 z-[1] border-b border-line bg-sunken px-3 py-1 text-2xs font-semibold uppercase tracking-[0.06em] text-faint">
      {children}
    </div>
  );
}

/** A piece of news, or a critical state: icon, title, the sentence, the time. */
function NewsRow({
  notice,
  seen,
  onOpen,
}: {
  notice: Notice;
  seen: boolean;
  onOpen: () => void;
}) {
  const style = SEVERITY[notice.severity];
  return (
    <li>
      <button
        type="button"
        onClick={onOpen}
        className={cx(
          "press flex w-full items-start gap-2.5 border-b border-line px-3 py-2.5 text-left last:border-0 hover:bg-sunken",
        )}
      >
        {/* Read is said with the inks, not with opacity: the row used to drop to 60%, which put its
            sentence at 2.8:1 against the menu. A read row keeps every line legible and loses only
            its emphasis — the tone on the icon and the weight on the title. */}
        <span className={cx("mt-[3px] shrink-0", seen ? "text-faint" : style.tone)}>
          <style.Icon size={14} {...ICON} />
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex items-center gap-1.5">
            <span className={cx("truncate text-base", seen ? "text-muted" : "font-medium text-ink")}>{notice.title}</span>
            {!seen && <span className={cx("h-[6px] w-[6px] shrink-0 rounded-full", style.dot)} />}
          </span>
          <span className="mt-0.5 block text-xs leading-snug text-muted">{notice.detail}</span>
          {notice.at && (
            <span className="mt-0.5 block text-xs text-faint">
              <RelativeTime value={notice.at} />
            </span>
          )}
        </span>
        <Icon.ChevronRight size={13} {...ICON} className="mt-[3px] shrink-0 text-faint" />
      </button>
    </li>
  );
}

/** A standing state: one quiet line — the title, its number, the page. The sentence is a
 *  hover away, because the number is what changes and the sentence is what does not. */
function StateRow({ notice, onOpen }: { notice: Notice; onOpen: () => void }) {
  const style = SEVERITY[notice.severity];
  return (
    <li>
      <Tooltip tip={notice.detail}>
        <button
          type="button"
          onClick={onOpen}
          className="press flex w-full items-center gap-2 border-b border-line px-3 py-1.5 text-left last:border-0 hover:bg-sunken"
        >
          <span className={cx("h-[6px] w-[6px] shrink-0 rounded-full", style.dot)} />
          <span className="min-w-0 flex-1 truncate text-sm text-ink">{notice.title}</span>
          {notice.count > 0 && (
            <span className={cx("shrink-0 font-mono text-sm font-semibold tabular-nums", style.tone)}>
              {notice.count}
            </span>
          )}
          <Icon.ChevronRight size={12} {...ICON} className="shrink-0 text-faint" />
        </button>
      </Tooltip>
    </li>
  );
}

export function NotificationBell({
  side = "bottom",
  align = "right",
}: {
  side?: "top" | "bottom";
  align?: "left" | "right";
}) {
  const navigate = useNavigate();
  const { news, standing, unread, critical, isLoading, markAllRead, markRead, isRead } =
    useNotifications();

  const count = unread.length;
  // The button's name, so it says what it is before how many: "9 new" alone named nothing.
  const label = useMemo(
    () =>
      count === 0
        ? "Notifications — nothing new"
        : `Notifications — ${count} new${critical ? `, ${critical} critical` : ""}`,
    [count, critical],
  );

  return (
    <Dropdown
      align={align}
      side={side}
      width={380}
      menu={false}
      label="Notifications"
      trigger={({ open, toggle }) => (
        <Tooltip tip={label} describes={false}>
          <button
            type="button"
            onClick={toggle}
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
                  "absolute -right-0.5 -top-0.5 flex h-[15px] min-w-[15px] items-center justify-center rounded-full px-[3px] font-mono text-2xs font-semibold",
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
        </Tooltip>
      )}
    >
      {(close) => {
        const open = (notice: Notice) => {
          markRead(notice);
          navigate(notice.to);
          close();
        };
        const urgent = standing.filter((notice) => notice.severity === "critical");
        const quiet = standing.filter((notice) => notice.severity !== "critical");
        return (
          <>
            <div className="flex items-center justify-between border-b border-line px-3 py-2">
              <span className="text-base font-semibold text-ink">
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

            <div className="scroll-area max-h-[460px]">
              {isLoading ? (
                <div className="space-y-2 p-3">
                  {[0, 1, 2].map((index) => (
                    <div key={index} className="h-9 rounded shimmer" />
                  ))}
                </div>
              ) : news.length === 0 && standing.length === 0 ? (
                <EmptyState
                  title="Nothing happened, and nothing is in the way"
                  hint="A run, a credit, a refusal or an import from the last two days lands here as it happens."
                  icon={<Icon.Ok size={16} {...ICON} />}
                  compact
                />
              ) : (
                <>
                  {urgent.length > 0 && (
                    <ul>
                      {urgent.map((notice) => (
                        <NewsRow
                          key={notice.key}
                          notice={notice}
                          seen={isRead(notice)}
                          onOpen={() => open(notice)}
                        />
                      ))}
                    </ul>
                  )}
                  <SectionLabel>What happened</SectionLabel>
                  {news.length === 0 ? (
                    <p className="px-3 py-2 text-xs text-faint">
                      Nothing in the last two days.
                    </p>
                  ) : (
                    <ul>
                      {news.map((notice) => (
                        <NewsRow
                          key={notice.key}
                          notice={notice}
                          seen={isRead(notice)}
                          onOpen={() => open(notice)}
                        />
                      ))}
                    </ul>
                  )}
                  {quiet.length > 0 && (
                    <>
                      <SectionLabel>In the way</SectionLabel>
                      <ul>
                        {quiet.map((notice) => (
                          <StateRow key={notice.key} notice={notice} onOpen={() => open(notice)} />
                        ))}
                      </ul>
                    </>
                  )}
                </>
              )}
            </div>

            <div className="border-t border-line bg-sunken px-3 py-1.5 text-xs text-muted">
              News from the last two days. A standing item leaves when it is fixed, on its page.
            </div>
          </>
        );
      }}
    </Dropdown>
  );
}
