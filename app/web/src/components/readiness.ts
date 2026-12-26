/**
 * Readiness in the operator's words — the one place `services/readiness.py`'s check keys are
 * translated into English.
 *
 * There were two copies. The Imports report kept one in `features/imports/vocabulary.tsx`
 * and Inventory kept another at the top of `InventoryPage.tsx`, and they had already drifted:
 * §119 added `other_sessions` to the imports map after the Batch07 report read *"3
 * other_sessions"* on the operator's screen, and nobody added it to Inventory — so the same
 * account, blocked on the same check, read *"someone else is still signed in"* in one screen
 * and the raw column name in the other. A vocabulary with two homes is a vocabulary that
 * disagrees with itself; this is the home.
 *
 * Two lengths, because the two screens have different room and the same fact has to fit both.
 * A **pill** in a 132px table column is `whitespace-nowrap` at 9.5px and takes about twenty
 * characters; the report's blocker list is a full-width row at 11.5px and can take a
 * sentence. Both are derived from one exhaustive record below, so a key can never have a
 * short label and no long one.
 *
 * `BLOCKER` is typed `Record<BlockerKey, …>`, which is what makes it exhaustive *by
 * construction* rather than by comment: add a check to `readiness.py`, add its key to
 * `BlockerKey`, and the build fails until both words exist.
 */

/** Every key `services/readiness.py` can return as an account's first failed check. */
export type BlockerKey =
  | "credentials"
  | "exit"
  | "flood"
  | "alive"
  | "stale"
  | "other_sessions"
  | "twofa"
  | "twofa_held"
  | "cleared"
  | "country"
  | "buyer";

const BLOCKER: Record<BlockerKey, { pill: string; sentence: string }> = {
  credentials: { pill: "no API credentials", sentence: "no API credentials" },
  exit: { pill: "exit not working", sentence: "exit not working" },
  // Telegram's own wait on the number (review T3). Its own words because it is the one blocker
  // that used to be shown as another: a verify that met the wait read *not verified yet* — or
  // *exit not working* by way of *Fresh exit* — about an exit that had just carried Telegram's
  // answer. Nothing to click: the app waits it out and asks again.
  flood: { pill: "Telegram wait", sentence: "Telegram asked this number to wait" },
  alive: { pill: "not verified yet", sentence: "not verified yet" },
  // It signed in, but too long ago: a run passes over it, and nothing checks it by itself (D175).
  // It read *ready* here until 2026-12-26, and every run left it out.
  stale: { pill: "check too old", sentence: "checked too long ago — verify it again" },
  // **shared** in the pill, the whole sentence on hover. "Another device" was the pill for a
  // while and it was accurate and useless: it is what the *sentence* says, at pill length, so
  // the column read as a description rather than as a state with a name. *Shared* is the
  // operator's own word for it and it names the thing — this account is not ours alone yet —
  // which is what makes it a state worth filtering the column by.
  //
  // The sentence keeps "another device" rather than "another session": the operator reads it
  // beside a sale the app *did* sign out of, and the words have to point away from us — it is
  // the registrator's phone, or an earlier buyer's attempt, and D57 signs it out before the
  // hand-over.
  other_sessions: { pill: "shared", sentence: "another device is still signed in" },
  // Not "2FA password missing", which Inventory used to say: what is missing is the *cloud
  // password*, and calling it a 2FA password reads as though a six-digit code went astray.
  twofa: { pill: "no cloud password", sentence: "cloud password we do not hold" },
  // Held cloud password still standing (todo §29): buyers ask for it or refuse the number, so
  // the app removes it with the held password before the account reads ready.
  twofa_held: { pill: "2FA removing", sentence: "held cloud password still set — removing before sale" },
  // Only while *Clear an account as it joins Active* is on (§261): the switch promises a
  // buyer receives a cleared account, so one still waiting for its clear is not ready — and it
  // needs nothing from anybody, which the sentence says.
  cleared: { pill: "clearing first", sentence: "being cleared before it can go out" },
  country: { pill: "country unresolved", sentence: "country unresolved" },
  // It said that nobody wants the number; the price can be there and only be too old to sell at.
  buyer: {
    pill: "no buyer now",
    sentence: "nobody to sell it to now — no buyer pays for the country, or every price is too old",
  },
};

/** The short form — for a pill in a table column. Indexable by any string; a key with no
 *  translation is absent rather than wrong, so a caller can fall through to the raw one. */
export const BLOCKER_LABEL: Record<string, string> = Object.fromEntries(
  Object.entries(BLOCKER).map(([key, words]) => [key, words.pill]),
);

/** The long form — for a list with a line to itself. */
export const BLOCKER_SENTENCE: Record<string, string> = Object.fromEntries(
  Object.entries(BLOCKER).map(([key, words]) => [key, words.sentence]),
);


/** Why a run ended, in the operator's words rather than the row's.
 *
 *  `stop_reason.replace(/_/g, " ")` was the whole of this, and it printed *buyer unavailable* —
 *  which is the column name, not an answer. The two screens that show it (the console header and
 *  the runs board) said it slightly differently, so it lives here once.
 */
export const STOP_REASON_WORDS: Record<string, string> = {
  error: "stopped on an error",
  blocked: "stopped — the buyer had blocked us",
  stopped_by_operator: "you stopped it",
  // The buyer, not the account: a bot under maintenance answers every number the same way, so
  // the run stops on the first one rather than spending the rest of the selection (D70). A
  // mini-app buyer says the same of the seller — not a member of its channel, throttled — so
  // the words name neither cause; the offer's own row does.
  buyer_unavailable: "stopped — the buyer is not taking numbers",
  // Twenty numbers in a row that would not dial (D82). One bad number is skipped and the run
  // walks on — that is the whole point of the split — so reaching this many in a row is not
  // bad stock, it is the exits, the vault or the network, and the sentence says where to look.
  stock: "stopped — 20 numbers in a row could not be dialled; check the exits",
  manual: "recorded by hand",
  // Written by startup recovery, never by a run: the app was closed (or the power went) while
  // this one was going, so it never wrote its own ending and the next start closed it. Without
  // a word here the board would fall through to `reason.replace(/_/g, " ")` and print the bare
  // column name at the operator, which is the thing `STOP_REASON_WORDS` exists to stop.
  interrupted: "stopped — the app closed while it was running",
  stop_requested: "you stopped it — it finished the account it was on",
  emergency_stopped: "you stopped it with the emergency stop",
  // Two sign-outs in a row refused with the same words (§5.9): the vault or the exit, not
  // the stock, so the run stops rather than handing every number over unsigned-out.
  settlement: "stopped — two sign-outs in a row were refused; check the vault and the exit",
  process_restart: "stopped — the app restarted while it was running",
  // Two numbers in a row handed over — the login code sent — with no receipt from the buyer
  // (D135, the owner's decision of 2026-11-18). Both are held for a person (D98); the run
  // stops rather than hand the next one into the same silence.
  handovers_unconfirmed:
    "stopped — two numbers in a row were handed over with no receipt from the buyer; " +
    "no more are handed over unconfirmed",
};

export function stopReasonWords(reason: string | null | undefined): string | null {
  if (!reason || reason === "completed") return null;
  return STOP_REASON_WORDS[reason] ?? reason.replace(/_/g, " ");
}
