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
 *
 * And one from 2026-12-26 (`todo.md` §53.1): **Waiting did not ask either**, and it ends in the
 * same place, on sale, a week later. It is asked the same question now, in its own words.
 */

import { pcTime } from "../../components/format.ts";

/** The skip's code for a release of a number a buyer may have (`possession.WITH_A_BUYER`). */
export const WITH_A_BUYER = "account.with_a_buyer";

/** The two moves that put a number on sale: at once, and when its wait ends. */
export type BackOnSale = "release" | "waiting";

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

/** The skips a release, or *Waiting*, left for a person: numbers a buyer may be signed in to. */
export function askedBeforeRelease(skipped: readonly BulkSkip[]): BulkSkip[] {
  return skipped.filter((skip) => skip.code === WITH_A_BUYER);
}

/** The line under a bulk click's toast. The skips the release question will ask about are
 *  that dialog's to say; any other skip is said first, because it is the one thing the
 *  operator cannot see for themselves. `null` when there is nothing to say. */
export function bulkHint(skipped: readonly BulkSkip[], fallback: string | null): string | null {
  const said = skipped.filter((skip) => skip.code !== WITH_A_BUYER);
  if (said.length === 0) return fallback;
  return `${said.length} skipped: ${pcTime(said[0].reason)}`;
}

/** The toast for a bulk click. One that changed nothing is not a success: every row refused used
 *  to be a green tick over *0 accounts queued* (`todo.md` §53, 14). */
export function bulkSaid(
  result: { changed: number; skipped: readonly BulkSkip[] },
  verb: string,
  hint: string | null,
): { tone: "success" | "error"; title: string; body: string | undefined } {
  if (result.changed === 0)
    return {
      tone: "error",
      title: "Nothing was changed",
      body: bulkHint(result.skipped, null) ?? undefined,
    };
  return {
    tone: "success",
    title: `${result.changed} account${result.changed === 1 ? "" : "s"} ${verb}`,
    body: bulkHint(result.skipped, hint) ?? undefined,
  };
}

/** Why a one-number move did not happen, in the server's words, or `null` when it did.
 *
 *  The sale window files a fate with the list's own request, and it said *Moved to …* whatever
 *  came back. The question about a buyer is the list's to ask, so this says where it is. */
export function notMoved(result: { changed: number; skipped: readonly BulkSkip[] }): string | null {
  if (result.changed > 0) return null;
  const skip = result.skipped[0];
  if (!skip) return "The server did not say why.";
  return skip.code === WITH_A_BUYER
    ? `${skip.reason}. The row's own menu asks you that, and takes your answer.`
    : skip.reason;
}

/** What to say after the sale window closed and the number did not go back on sale: a login code
 *  was read, so the buyer may have it. `null` when the number simply went back. */
export function notReleased(
  phone: string,
  answer: { availability: string; detail?: string | null },
): { title: string; body: string } | null {
  if (!answer.detail) return null;
  const where = answer.availability === "held" ? "held" : "set aside";
  return { title: `+${phone} is ${where}, not released`, body: answer.detail };
}

/** The question before a number a buyer may have goes back on sale, at once or when its wait
 *  ends: who has it, what the move means, and what the person is saying by answering yes.
 *
 *  `move` has no default: a question worded for one move and sent as the other would be
 *  answered for the wrong one. */
export function releaseQuestion(
  asked: readonly BulkSkip[],
  move: BackOnSale,
): {
  title: string;
  lines: string[];
  meaning: string;
  confirm: string;
  /** The other button. The number may be held, set aside or waiting, and it stays so. */
  keep: string;
} {
  const one = asked.length === 1;
  const buyers = [...new Set(asked.map((skip) => skip.buyer).filter((name): name is string => !!name))];
  const who = buyers.length === 1 ? buyers[0] : "a buyer";
  const waits = move === "waiting";
  return {
    // The move first, for *Waiting*: the dialog cuts a long title at its end.
    title: waits
      ? `Move to Waiting? ${one ? `${buyers[0] ?? "A buyer"} may have it` : "Buyers may have them"}`
      : one
        ? `Release a number ${who} may have?`
        : `Release ${asked.length} numbers buyers may have?`,
    lines: asked.map(
      (skip) =>
        `+${skip.phone} — with ${skip.buyer ?? "a buyer"}${skip.offer_id ? ` (offer #${skip.offer_id} is not closed)` : ""}`,
    ),
    meaning:
      `${waits ? "When the wait ends, in seven days" : "Released"}, ` +
      `${one ? "it is" : "they are"} back on sale, and the next run can give ` +
      `${one ? "it" : "them"} to another buyer. Read ${buyers.length === 1 ? `${who}'s` : "the buyer's"} ` +
      `chat first. ${waits ? "Choose Waiting" : "Release"} only when the buyer does not have ` +
      "the number: it refused it, or never signed in. " +
      `If ${one ? "the buyer has it, leave it" : "a buyer has one, leave it"} and record that sale with ` +
      "Sell by hand; a number that is set aside needs Hold back first.",
    confirm:
      (one ? "The buyer does not have it — " : "The buyers do not have them — ") +
      (waits ? "set to Waiting" : "release"),
    keep: one ? "Leave it as it is" : "Leave them as they are",
  };
}
