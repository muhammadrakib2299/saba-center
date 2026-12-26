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
 * would retry for ever, so the connection is closed and tried again on a slowing clock — and
 * each failure has the session read again, so a locked app shows its unlock screen and stops
 * asking (`./liveStream`, review L1).
 */
import { useEffect, useSyncExternalStore } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { followStream, type StreamState } from "./liveStream";

export type LiveState = StreamState;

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
    ["account-readiness"],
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
    ["account"],
    ["account-readiness"],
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
    ["account"],
    ["account-readiness"],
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
    // The side panel's *Ready to sell?*. It said *never verified* after a check that had passed.
    ["account-readiness"],
    ["sell-overview"],
    ["dashboard"],
    ["notifications"],
  ],
  "books.updated": [["buyers"], ["dashboard"]],
  "sync.finished": [["seller-sync-runs"], ["seller"], ["seller-history"], ["prices"]],
};

export function useLiveEvents(enabled = true) {
  const queryClient = useQueryClient();
  useEffect(() => {
    if (!enabled || typeof EventSource === "undefined") return;
    return followStream({
      connect: () => new EventSource("/api/v1/events"),
      events: Object.keys(STALE),
      onEvent: (type) => {
        for (const key of STALE[type]) queryClient.invalidateQueries({ queryKey: key });
      },
      onState: set,
      // Read the session again, now — which is what the gate draws from. If the app has
      // locked itself, the unlock screen replaces this shell and the stream stops with it,
      // in a background window as well: the gate's own thirty-second look does not run there,
      // and this stream used to go on asking every five seconds until somebody came back
      // (review L1). If it was only the network, the session says nothing has changed and
      // `followStream` waits, a little longer each time.
      onFailure: () => queryClient.invalidateQueries({ queryKey: ["session"] }),
      setTimer: (run, ms) => window.setTimeout(run, ms),
      clearTimer: (timer) => window.clearTimeout(timer as number),
    });
  }, [enabled, queryClient]);
}
