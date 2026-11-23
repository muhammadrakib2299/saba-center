/**
 * What the Imports page's *Deliveries* tab says about one delivery (D215): its state in one word
 * with a tone, and what came in it. Pure, so `deliveryWords.test.mjs` runs it under Node as it is.
 */

export type DeliveryLike = {
  status: "pending" | "accepted" | "rejected";
  stopped_at?: string | null;
  pairs_count: number;
  file_count: number;
};

export type DeliveryState = { label: string; tone: "good" | "warn" | "neutral"; hint: string };

/** A delivery's state as the tab shows it. A pending one whose import stopped part way says so:
 *  accepting it again imports the rest (review I4). */
export function deliveryState(delivery: DeliveryLike): DeliveryState {
  if (delivery.status === "accepted") {
    return { label: "imported", tone: "good", hint: "Accepted and handed to an import" };
  }
  if (delivery.status === "rejected") {
    return { label: "refused", tone: "neutral", hint: "Turned away; nothing was imported" };
  }
  if (delivery.stopped_at) {
    return { label: "stopped", tone: "warn", hint: "Its import did not finish. Accept it again to import the rest" };
  }
  return { label: "waiting", tone: "warn", hint: "Waiting for someone to accept it" };
}

/** What came in a delivery: its pairs, and any files that are not part of one. */
export function deliveryContents(delivery: DeliveryLike): string {
  const pairs = `${delivery.pairs_count} ${delivery.pairs_count === 1 ? "pair" : "pairs"}`;
  const loose = delivery.file_count - delivery.pairs_count * 2;
  return loose > 0 ? `${pairs} · ${loose} more ${loose === 1 ? "file" : "files"}` : pairs;
}

/** How many deliveries are waiting for someone, counting a stopped one: the tab's badge. */
export function waitingCount(deliveries: readonly DeliveryLike[]): number {
  return deliveries.filter((delivery) => delivery.status === "pending").length;
}
