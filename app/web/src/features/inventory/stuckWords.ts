/**
 * What Inventory says on a row whose last dial never reached Telegram's answer.
 *
 * Pure, so `stuckWords.test.mjs` can pin it under Node.
 *
 * **The app mends these by itself (D175), and the row has to say so.** One word — *unreachable*
 * — stood on every such row, and it is the word that sends a person to *Try a fresh exit*. It
 * read the same on a row the app was about to try again in ten minutes, on one whose fourteen
 * days of retries were over, and on an installation with the fix switched off. The server now
 * sends `retry_at`: when the account's wait on the ladder is up, or null when nothing asks about
 * it by itself. A row being mended says when and that there is nothing to do; a row that is not
 * says so and names the two buttons.
 *
 * **A wait Telegram named is not *unreachable*** (review T3): its exit carried Telegram's answer
 * and is not changed. Its two tips promised *"the app asks again on its own"* and *"verified
 * again on its own within the hour"* for the month the ladder was switched off (2026-10-18 to
 * 2026-11-18). They promise it only when `retry_at` says it is true.
 */

import { momentLabel } from "../../components/format.ts";
import { countdown } from "./accountWords.ts";

export type StuckRow = {
  verify_result: string | null;
  flood_until: string | null;
  retry_at: string | null;
};

export type StuckWords = {
  text: string;
  tone: "warn" | "info";
  tip: string;
};

/** An account in stock with no exit: nothing dials it, so *never proved* named the wrong thing to
 *  mend. `null` for one that has an exit, and for a sold or set-aside one, which needs none. */
export function noExitWords(row: { proxy_id: number | null; availability: string }): StuckWords | null {
  if (row.proxy_id !== null || row.availability === "sold" || row.availability === "quarantined") return null;
  return {
    text: "no exit",
    tone: "warn",
    tip: "It has no exit, and nothing dials it until it has one. Change proxy, in its menu, gives it one.",
  };
}

/** The switch, as App settings → Workers names it. */
const SWITCH = "Fix stuck accounts automatically";

const WHAT_IT_TRIES =
  "through the exit it has if that carries Telegram, otherwise a fresh one from the same provider " +
  "in its country, otherwise one from the other connected provider";

export function stuckWords(row: StuckRow, now: number = Date.now()): StuckWords | null {
  if (row.verify_result !== "unreachable") return null;
  const mending = row.retry_at !== null;

  if (row.flood_until) {
    const until = new Date(row.flood_until);
    if (until.getTime() > now) {
      return {
        text: "Telegram wait",
        tone: "info",
        tip:
          `Telegram asked this number to wait until ${momentLabel(until)}. Its exit is fine and is not changed. ` +
          (mending
            ? "The app asks again by itself after that."
            : `Use Verify now once the wait is over — ${SWITCH} is off, so nothing asks again unasked.`),
      };
    }
    return {
      text: "wait over",
      tone: "info",
      tip:
        "Telegram's wait on this number is over. " +
        (mending
          ? "The app verifies it again at its next hourly pass, through the exit it has."
          : `Use Verify now — ${SWITCH} is off, so nothing asks again unasked.`),
    };
  }

  if (!mending) {
    return {
      text: "unreachable",
      tone: "warn",
      tip:
        `Not retried by itself: ${SWITCH} is off (App settings → Workers), its fourteen days of retries ` +
        "are over, or it is not an account the app dials. Use Try a fresh exit or Change proxy from its menu.",
    };
  }

  const left = countdown(row.retry_at as string, now);
  if (left === "due now") {
    return {
      text: "unreachable · retry due",
      tone: "warn",
      tip: `Its wait is up: the app asks Telegram again by itself at its next hourly pass — ${WHAT_IT_TRIES}. Nothing to do here.`,
    };
  }
  return {
    text: `unreachable · retry in ${left}`,
    tone: "warn",
    tip:
      `The app asks Telegram again by itself after ${momentLabel(row.retry_at)} — ` +
      `${WHAT_IT_TRIES}. Nothing to do here.`,
  };
}
