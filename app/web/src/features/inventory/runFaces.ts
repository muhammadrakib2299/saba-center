/**
 * What the run console says about each account, and about the run so far — its faces.
 *
 * Pure, and free of React, so the words can be pinned under Node (`runFaces.test.mjs`) against
 * offers shaped exactly as `GET /sell/runs/{id}/live` sends them. They lived inside
 * `RunConsole.tsx` until 2026-11-18, where two of them were wrong and nothing could say so:
 *
 * - **A received account read *No marker matched · No sale*, grey.** The buyer had sent its
 *   receipt and our session was still on the account — the run holds the sign-out to the end
 *   of the batch when asked to, and a sign-out that did not go through leaves it there too. A
 *   receipt is always *no marker matched* to the classifier (the markers read the later credit,
 *   bug #18), and no sale is written until the door. So the row said nothing had happened about
 *   the one account that most needed a person, and the header said *0 sold · $0.00*.
 * - **A sale the buyer refused read *Pending $0.40*.** `rejected_at` was never sent to the
 *   console, so the *Money* fact could not tell a refused sale from one inside its window.
 */

import type { LiveOffer } from "../../api/client";
// The `.ts` is for Node, which resolves no import without its extension (see `chat.ts`).
import { shortReason } from "../../components/format.ts";

export type FaceTone = "good" | "warn" | "bad" | "info" | "neutral";

/** One account's outcome as a sticker: a word, in the tone of what happened. */
export type Sticker = { word: string; tone: FaceTone; busy?: boolean };

/** Stages where we are waiting on the buyer rather than doing something. */
export const WAITING = new Set(["awaiting_prompt", "awaiting_otp_request", "awaiting_receipt", "buyer_processing"]);

/** The sticker, and the tally chip, of an account the buyer has and we are still signed in to. */
export const SIGN_OUT_OWED = "Received — sign-out owed";

/** What the console says about a sale the buyer refused: the money is not coming. */
export const REFUSED_MONEY = "Refused — nothing will be paid";

type Face = Pick<LiveOffer, "stage" | "verdict" | "detail" | "sale" | "handover_ack" | "signed_out">;

/** The buyer refused it (**D62**): the offer's own verdict, or the sale's stamp, whichever the
 *  console reads first — the record pass can void a sale before the run reads it back. */
function refused(offer: Face): boolean {
  return offer.verdict === "rejected" || !!offer.sale?.rejected_at;
}

/** The buyer has the account and our session is still on it, with no sale written yet.
 *
 *  `handover_ack` is set only where the sign-out is owed — a receipt naming this number, a
 *  standing sign-out requirement, a price and a window (`selling._offer_one`) — so this is the
 *  account a person must not lose sight of: in the run's end-of-batch hold, in the moment
 *  before the inline door, or after a sign-out that did not go through. */
export function signOutOwed(offer: Face): boolean {
  return offer.handover_ack && !offer.signed_out && !offer.sale && !refused(offer) && offer.verdict !== "duplicate";
}

/** One account's outcome as a sticker.
 *
 *  **The buyer's word outranks our sign-out** (D62): an account handed back — "rejected due to
 *  spam!", edited over the receipt after we had signed out — is not a sale, whatever became of
 *  the credential. And a duplicate is not a sale either: the buyer already had the number, and
 *  nothing changed hands. */
export function stickerOf(offer: Face, running: boolean): Sticker {
  if (refused(offer)) return { word: "Refused", tone: "bad" };
  if (offer.sale?.verified_at) return { word: "Paid", tone: "good" };
  // TG GET's "active session … wait 24 hours" is not a refusal: it re-checks a day later and
  // pays — 437 of 457 on the record, every one exactly 24 hours on (2026-11-18).
  if (offer.sale?.blocked_at) return { word: "Waiting 24h", tone: "warn" };
  if (offer.sale) return { word: "Sold", tone: "good" };
  // Before *Sold* on the verdict alone: until the door writes the sale and signs it out, the
  // account is with the buyer and still ours to sign out — the thing a person has to see.
  if (signOutOwed(offer)) return { word: SIGN_OUT_OWED, tone: "warn" };
  if (offer.verdict === "sold") return { word: "Sold", tone: "good" };
  if (offer.verdict === "duplicate") return { word: "Duplicate", tone: "neutral" };
  // A connection that never completed is not a refusal: the buyer said nothing at all.
  if (offer.verdict === "failed") return { word: "Failed", tone: "bad" };
  if (offer.verdict === "blocked") return { word: "Blocked", tone: "bad" };
  if (offer.verdict === "country_full") return { word: "Full", tone: "warn" };
  if (offer.verdict === "needs_2fa") return { word: "2FA", tone: "warn" };
  if (offer.verdict === "rehearsed") return { word: "Rehearsed", tone: "neutral" };
  if (offer.verdict === "skipped_already_tried") return { word: "Skipped", tone: "neutral" };
  if (offer.stage === "done") return { word: "No sale", tone: "neutral" };
  // A run that has ended is talking to nobody. An account it left part-way — a stop, a crash, a
  // power cut, which recovery closes as *stopped* without touching the stage — is where the run
  // ended, and it read *Buyer's turn* and pulsed as if the chat were still going (§271).
  if (!running)
    return !offer.stage || offer.stage === "queued"
      ? { word: "Not reached", tone: "neutral" }
      : { word: "Stopped here", tone: "neutral" };
  if (!offer.stage || offer.stage === "queued") return { word: "Queued", tone: "neutral" };
  if (WAITING.has(offer.stage)) return { word: "Buyer's turn", tone: "warn", busy: true };
  return { word: "Talking", tone: "info", busy: true };
}

export type Tally = {
  sold: number;
  /** Received, and our session still on the account: a sign-out is owed. */
  received: number;
  duplicate: number;
  refused: number;
  failed: number;
  rehearsed: number;
  nothing: number;
};

/** The offers that count as sold: a sale booked that the buyer has not refused — the rule the
 *  server's `booked` counts by (`selling.booked_by_run`), so the money beside the count,
 *  `booked_cents`, is the money of exactly these. */
export function bookedOf<T extends Face>(offers: readonly T[]): T[] {
  return offers.filter((offer) => offer.sale && !refused(offer));
}

/** What the run has done so far, each account in exactly one count — the one its sticker
 *  would put it in. A blocked account with a sale booked is sold and waiting on a sign-out,
 *  not failed as well; a received one still owed its sign-out is neither sold nor *no sale*. */
export function tallyOf(offers: readonly Face[]): Tally {
  const booked = new Set(bookedOf(offers));
  const count = (test: (offer: Face) => boolean) => offers.filter(test).length;
  const unsold = (offer: Face) => !booked.has(offer);
  return {
    sold: booked.size,
    received: count(signOutOwed),
    duplicate: count((o) => unsold(o) && o.verdict === "duplicate"),
    refused: count(refused),
    failed: count((o) => unsold(o) && (o.verdict === "failed" || o.verdict === "blocked")),
    rehearsed: count((o) => o.verdict === "rehearsed"),
    nothing: count(
      (o) =>
        unsold(o) &&
        !refused(o) &&
        !signOutOwed(o) &&
        o.stage === "done" &&
        !o.verdict?.match(/^(duplicate|failed|blocked|sold|rehearsed)$/),
    ),
  };
}

/** The money dimension: a word, and the figure beside it when there is one.
 *
 *  A refusal first: a refused sale keeps its row and its price (`refusals.apply`), and a price
 *  under the word *Pending* is a promise the buyer has already broken. */
export function moneyFact(offer: Face & Pick<LiveOffer, "quoted_price_cents">): {
  word: string;
  cents: number | null;
} {
  if (offer.sale?.rejected_at) return { word: REFUSED_MONEY, cents: null };
  if (offer.sale?.verified_at) return { word: "Confirmed", cents: offer.sale.price_cents };
  if (offer.sale?.blocked_at) return { word: "Pending · re-check", cents: offer.sale.price_cents };
  if (offer.sale) return { word: "Pending", cents: offer.sale.price_cents };
  if (offer.quoted_price_cents) return { word: "Quoted", cents: offer.quoted_price_cents };
  return { word: "—", cents: null };
}

/** The buyer's reason for an account that is done without a sale — refused, failed, blocked,
 *  a duplicate, a cloud password, a full country — cut to its fact. `null` while it is still
 *  going, or sold, or when the run recorded no reason. */
export function reasonOf(offer: Face): string | null {
  if (offer.stage !== "done" || !offer.detail) return null;
  if (offer.sale || offer.verdict === "sold") return null;
  if (!offer.verdict || offer.verdict === "rehearsed") return null;
  // A settlement step is machinery, not the buyer's word; the Facts under the list read it.
  if (offer.detail.startsWith("settlement:")) return null;
  // The classifier's honest note about a receipt — no *verdict* marker matched it — is not a
  // reason: the receipt was read, as the hand-over. A sign-out that failed, or a batch that
  // ended before its sign-out, writes its own sentence here, and that one is shown.
  if (signOutOwed(offer) && offer.detail.trim().toLowerCase() === "no marker matched") return null;
  return shortReason(offer.detail);
}
