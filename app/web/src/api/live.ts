/**
 * The live feed: `GET /api/v1/events`, server-sent, one direction (D58).
 *
 * Every screen already polls on a timer and is correct without this. What the stream adds is
 * *latency*: a price the server read from a channel post a second ago used to be up to two
 * minutes old on the Prices page. Each event here is treated as **refetch this** — a
 * `price.updated` invalidates the price queries, it never patches a cell — so a dropped
 * stream costs nothing but speed, and nothing on screen can disagree with the server.
 *
 * One connection per signed-in shell. The browser's own EventSource reconnects on its own
 * after a network blip; after the server refuses (a locked vault, a signed-out session) it
 * would retry for ever, so the hook closes it and tries again on a slow clock instead.
 */
import { useEffect, useSyncExternalStore } from "react";
import { useQueryClient } from "@tanstack/react-query";

export type LiveState = "off" | "connecting" | "live" | "reconnecting";

let state: LiveState = "off";
const listeners = new Set<() => void>();

function set(next: LiveState) {
  if (state === next) return;
  state = next;
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** What the feed is doing right now — for a small dot beside a heading, nothing more. */
export function useLiveState(): LiveState {
  return useSyncExternalStore(subscribe, () => state, () => state);
}

/** Which queries each event makes stale. Keys are prefixes: `["prices"]` covers every
 *  `["prices", …]` query. Kept as data so a new event is one line here, not a hook per page. */
const STALE: Record<string, string[][]> = {
  "price.updated": [
    ["prices"],
    ["price-changes"],
    ["price-sparklines"],
    ["price-history"],
    ["price-moves"],
    ["sell-overview"],
    ["dashboard"],
  ],
  "price.alert": [["price-alerts"], ["notifications"]],
  "sale.recorded": [
    ["sales"],
    ["sales-summary"],
    ["price-history"],
    ["dashboard"],
    ["accounts"],
    ["buyers"],
  ],
  "run.finished": [
    ["runs"],
    ["accounts"],
    ["account-stats"],
    ["sales"],
    ["sales-summary"],
    ["dashboard"],
    ["notifications"],
  ],
  // D63 — the screens follow the connected account. Each of these is a fact the worker
  // writes on its own clock (the five-minute record top-up, the hourly rescan, the health
  // check, a run's read-back), and each screen used to learn of it on its own timer or not
  // at all: the Buyer history tab never refetched, the Sales page never heard a sale settle.
  "record.updated": [
    ["seller-history"],
    ["seller-history-messages"],
    ["seller-history-posts"],
    ["seller"],
    ["sellers"],
    ["buyers"],
  ],
  "sale.updated": [
    ["sales"],
    ["sales-summary"],
    ["dashboard"],
    ["buyers"],
    ["accounts"],
    ["account-stats"],
    ["notifications"],
  ],
  "seller.updated": [
    ["sellers"],
    ["seller"],
    ["seller-scan"],
    ["seller-conversations"],
    ["seller-reachable"],
    ["seller-sync-runs"],
    ["seller-history"],
  ],
  "account.updated": [
    ["accounts"],
    ["account-stats"],
    ["account"],
    ["sell-overview"],
    ["dashboard"],
    ["notifications"],
  ],
  "books.updated": [["buyers"], ["dashboard"]],
  "sync.finished": [["seller-sync-runs"], ["seller"], ["seller-history"], ["prices"]],
};

const RETRY_MS = 5_000;

export function useLiveEvents(enabled = true) {
  const queryClient = useQueryClient();
  useEffect(() => {
    if (!enabled || typeof EventSource === "undefined") return;
    let source: EventSource | null = null;
    let retry: number | undefined;
    let stopped = false;

    const open = () => {
      set("connecting");
      source = new EventSource("/api/v1/events");
      source.onopen = () => set("live");
      for (const [type, keys] of Object.entries(STALE)) {
        source.addEventListener(type, () => {
          for (const key of keys) queryClient.invalidateQueries({ queryKey: key });
        });
      }
      source.onerror = () => {
        // EventSource retries on its own for a network blip; a refusal (401, 423) would have
        // it retrying every few seconds for ever. Close, and come back on a slow clock.
        source?.close();
        source = null;
        if (stopped) return;
        set("reconnecting");
        retry = window.setTimeout(open, RETRY_MS);
      };
    };

    open();
    return () => {
      stopped = true;
      if (retry !== undefined) window.clearTimeout(retry);
      source?.close();
      set("off");
    };
  }, [enabled, queryClient]);
}
