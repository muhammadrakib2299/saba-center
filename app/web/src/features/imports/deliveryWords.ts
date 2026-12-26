/**
 * What the Imports page's *Deliveries* tab says about one delivery (D215): its state in one word
 * with a tone, and what came in it. Pure, so `deliveryWords.test.mjs` runs it under Node as it is.
 */

/** Where a client's delivery has got to on its way to the hub (D234). */
export type HubHandoff = {
  /** waiting: to be sent, or being tried again · sent: the hub has it and is checking ·
   *  done: checked · parked: the hub refused it, and a person has to send it again. */
  state: "waiting" | "sent" | "done" | "parked";
  error?: string | null;
  attempts?: number;
  /** How the hub's check of its accounts came out, once it has. */
  accounts?: { accepted: number; duplicate: number; rejected: number; quarantined: number } | null;
  /** How many files the hub refused, when center kept the delivery's files because of them. */
  kept?: number | null;
};

export type DeliveryLike = {
  status: "pending" | "accepted" | "rejected" | "sent_to_hub";
  stopped_at?: string | null;
  pairs_count: number;
  file_count: number;
  /** Set for a delivery a client sent with a key tied to them: it is the hub's, and is never
   *  accepted here. */
  hub?: HubHandoff | null;
};

export type DeliveryState = { label: string; tone: "good" | "warn" | "neutral"; hint: string };

/** A delivery's state as the tab shows it. A pending one whose import stopped part way says so:
 *  accepting it again imports the rest (review I4). */
export function deliveryState(delivery: DeliveryLike, hubClosed = false): DeliveryState {
  if (delivery.hub) return hubState(delivery.hub, hubClosed);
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

/** What is on its way to the hub -- a client's delivery from center, or an import from a
 *  desktop (D235): where it is, and how it came out there. */
export function hubState(hub: HubHandoff, closed = false): DeliveryState {
  if (hub.state === "done") {
    const counts = hub.accounts;
    const said = counts
      ? `${counts.accepted} accepted · ${counts.duplicate} already there · ${counts.rejected} refused · ${counts.quarantined} held`
      : "Checked by the hub";
    // What the hub refused, or threw away for a number it already holds, is nowhere else: the
    // files stay until a person has looked (H-INTAKE-1).
    if (!hub.kept) return { label: "at the hub", tone: "good", hint: said };
    const refused = counts ? counts.rejected : hub.kept;
    const already = counts ? counts.duplicate : 0;
    const why = [
      refused ? `The hub refused ${refused}` : null,
      already ? `${already} ${already === 1 ? "number was" : "numbers were"} already at the hub` : null,
    ]
      .filter(Boolean)
      .join("; ");
    return {
      label: refused ? "at the hub, some refused" : "at the hub, some already there",
      tone: "warn",
      hint: `${said}. ${why}: this delivery's files are kept here. Dismiss it when you have looked.`,
    };
  }
  if (hub.state === "sent") {
    return { label: "sent to the hub", tone: "good", hint: "The hub has it and is checking the accounts" };
  }
  if (hub.state === "parked") {
    return { label: "parked", tone: "warn", hint: hub.error || "The hub refused it. Put it right, then send it again" };
  }
  if (closed) {
    return {
      label: "waits for the hub",
      tone: "neutral",
      hint: "The hub is closed. It is sent by itself once the hub answers again, and is this computer's until then",
    };
  }
  return {
    label: "going to the hub",
    tone: hub.error ? "warn" : "neutral",
    hint: hub.error ? `Trying again: ${hub.error}` : "Waiting its turn to be sent to the hub",
  };
}

/** A delivery nobody accepts here: a client's, handed to the hub. */
export function isForTheHub(delivery: DeliveryLike): boolean {
  return Boolean(delivery.hub);
}

/** What came in a delivery: its pairs, and any files that are not part of one. */
export function deliveryContents(delivery: DeliveryLike): string {
  const pairs = `${delivery.pairs_count} ${delivery.pairs_count === 1 ? "pair" : "pairs"}`;
  const loose = delivery.file_count - delivery.pairs_count * 2;
  return loose > 0 ? `${pairs} · ${loose} more ${loose === 1 ? "file" : "files"}` : pairs;
}

/** How many deliveries are waiting for someone, counting a stopped one: the tab's badge. */
export function waitingCount(deliveries: readonly DeliveryLike[]): number {
  // A client's delivery waits for nobody: it goes to the hub by itself. A parked one does
  // wait: somebody has to read why and send it again.
  return deliveries.filter(
    (delivery) =>
      delivery.status === "pending" &&
      (!delivery.hub || delivery.hub.state === "parked" || Boolean(delivery.hub.kept)),
  ).length;
}
