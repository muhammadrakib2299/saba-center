/**
 * What the list does with ticks, and with the answer a bulk click comes back with.
 *
 * Two faults from the 2026-11-18 read of selling from Inventory (`bugs.md`, F2 and F8):
 *
 * - **A tick outlived its row.** The selection was cleared when the view changed and never when
 *   a poll took a row off the tab, so the bar went on acting on a number nobody could see any
 *   more — one a run had just taken, say, which the server now refuses (`account.in_a_sale`).
 * - **Release did not ask.** *Release* on a number a buyer may be signed in to — a sign-out
 *   still owed, an answer nobody could read (D98) — was the same one click as on a number the
 *   operator had merely held back, and put the buyer's number back on sale. The server now
 *   leaves such a number where it is and says why (`account.with_a_buyer`); the page asks the
 *   person, naming the buyer, and only their answer sends the release again with the word that
 *   the buyer does not have it.
 */

/** The skip's code for a release of a number a buyer may have (`possession.WITH_A_BUYER`). */
export const WITH_A_BUYER = "account.with_a_buyer";

export type BulkSkip = {
  phone: string;
  reason: string;
  /** The refusal's code, when the server refused by rule rather than by accident. */
  code?: string;
  /** For `account.with_a_buyer`: who may have the number, and the offer that says so. */
  buyer?: string;
  offer_id?: number;
};

/** The ticks that still name a row of the answer just read.
 *
 *  The same set back when nothing has gone, so a poll that changes nothing re-renders nothing. */
export function pruneSelection(selected: Set<string>, rows: readonly { phone: string }[]): Set<string> {
  if (selected.size === 0) return selected;
  const shown = new Set(rows.map((row) => row.phone));
  let gone = false;
  for (const phone of selected) {
    if (!shown.has(phone)) {
      gone = true;
      break;
    }
  }
  if (!gone) return selected;
  return new Set([...selected].filter((phone) => shown.has(phone)));
}

/** The skips a release left for a person: numbers a buyer may be signed in to. */
export function askedBeforeRelease(skipped: readonly BulkSkip[]): BulkSkip[] {
  return skipped.filter((skip) => skip.code === WITH_A_BUYER);
}

/** The line under a bulk click's toast. The skips the release question will ask about are
 *  that dialog's to say; any other skip is said first, because it is the one thing the
 *  operator cannot see for themselves. `null` when there is nothing to say. */
export function bulkHint(skipped: readonly BulkSkip[], fallback: string | null): string | null {
  const said = skipped.filter((skip) => skip.code !== WITH_A_BUYER);
  if (said.length === 0) return fallback;
  return `${said.length} skipped: ${said[0].reason}`;
}

/** The question before a number a buyer may have is released: who has it, what releasing
 *  means, and what the person is saying by answering yes. */
export function releaseQuestion(asked: readonly BulkSkip[]): {
  title: string;
  lines: string[];
  meaning: string;
  confirm: string;
} {
  const one = asked.length === 1;
  const buyers = [...new Set(asked.map((skip) => skip.buyer).filter((name): name is string => !!name))];
  const who = buyers.length === 1 ? buyers[0] : "a buyer";
  return {
    title: one ? `Release a number ${who} may have?` : `Release ${asked.length} numbers buyers may have?`,
    lines: asked.map(
      (skip) =>
        `+${skip.phone} — with ${skip.buyer ?? "a buyer"}${skip.offer_id ? ` (offer #${skip.offer_id} is not closed)` : ""}`,
    ),
    meaning:
      `Released, ${one ? "it is" : "they are"} back on sale, and the next run can give ` +
      `${one ? "it" : "them"} to another buyer. Read ${buyers.length === 1 ? `${who}'s` : "the buyer's"} ` +
      "chat first. Release only when the buyer does not have the number: it refused it, or " +
      "never signed in.",
    confirm: one ? "The buyer does not have it — release" : "The buyers do not have them — release",
  };
}
