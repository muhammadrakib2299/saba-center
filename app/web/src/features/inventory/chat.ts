/**
 * A run's transcript, read as a chat (§270).
 *
 * Asked 2026-09-18, of the run console: *"don't need to show in UI full text like make it short
 * and clean, and this modal make it like a mobile device, and our system nicely sent numbers and
 * otp code like nice way chatting or conversation"*. The transcript is the run's own record —
 * every line is `{direction, text, at}` — and it was printed raw: TG-LioN's receipt alone is six
 * lines with a rule across it, TG GET's is four, and the app's own notes were sentences written
 * for a log.
 *
 * Each line is read here into what a chat bubble needs: which side it sits on, what kind of
 * bubble it is, a few words and an emoji. **The words the buyer actually sent stay one hover
 * away** — `original` — so nothing is lost, only put behind the short form. Numbers are masked
 * wherever they appear, the way the console's own list masks them; and the login code is never
 * in the transcript at all (it is written `«login code»`, **D44**) — a line that looks like a
 * code anyway is drawn as the masked key bubble, never as digits.
 *
 * Pure, and free of React, so `tests/test_a_run_reads_like_a_chat.py` can run it under Node
 * against the sentences the buyers and the run really write.
 */

// The `.ts` is for Node: `tests/test_a_run_reads_like_a_chat.py` runs this file as it is, and
// Node resolves no import without its extension. One `clip` for both readers (§271).
import { clip } from "../../components/notes.ts";

export type ChatSide = "out" | "in" | "note";
export type ChatKind =
  | "command" // /sell, /start
  | "number" // the number going over
  | "code" // the login code going over — masked, always
  | "ask-number" // the buyer asking for a number
  | "ask-code" // the buyer asking for the code
  | "wait" // "please wait", "processing", "checking code"
  | "receipt" // the buyer has the account
  | "paid" // the buyer's credit
  | "refusal" // spam, frozen, deleted, expired
  | "duplicate" // the buyer already has this number
  | "full" // the country is full
  | "text"; // anything else

export type ChatTone = "good" | "warn" | "bad" | "info" | "neutral";

export type ChatLine = {
  side: ChatSide;
  kind: ChatKind;
  /** What the bubble says. */
  text: string;
  emoji: string;
  tone: ChatTone;
  /** For a receipt or a credit: the money, as the buyer named it. */
  price?: string | null;
  /** For a receipt: how long until the buyer confirms, as the buyer named it — `18h`. */
  confirmsIn?: string | null;
  /** The whole line as it was written, numbers masked — for the hover. */
  original: string;
  /** A buyer's line about **another** number than this account's, masked — the run hears every
   *  reply while it waits, and one about the number before lands in this one's wait. */
  about?: string;
};

/** A phone number the way the console's list prints one — the server's own mask
 *  (`domain/phones.mask`): the first five digits, the last three, no `+`. The number bubble
 *  kept the `+` and read `+66951…567` beside a list reading `66951…567` (§271). */
export function maskNumber(raw: string): string {
  const digits = raw.replace(/\D/g, "");
  if (digits.length < 9) return raw;
  return `${digits.slice(0, 5)}…${digits.slice(-3)}`;
}

/** An account's number as the selling window shows it. */
export function shownNumber(row: { phone?: string; phone_masked: string }): string {
  return row.phone ? `+${row.phone}` : row.phone_masked;
}

/** A phone number inside a sentence: a `+` and nine or more digits, with spaces or dashes
 *  between them, or nine to fifteen digits in a row. **Not a date:** `2026-08-26 02:08:29` is ten
 *  digits with dashes between them, and TG GET's ban notice lost its end time to the mask when
 *  any run of them passed for a number (§271). */
const PHONE = /\+\d[\d\s-]{7,}\d|(?<![\d-])\d{9,15}(?![\d-])/g;

/** Every phone number in a text, masked. */
export function maskNumbers(text: string): string {
  return text.replace(PHONE, (found) => maskNumber(found));
}

/** The first phone number a text names, as its digits — or `null`. */
function numberIn(text: string): string | null {
  const found = text.match(PHONE)?.[0];
  return found ? found.replace(/\D/g, "") : null;
}

/** An amount in a buyer's words — `Sell price: 0.20 USD`, `Price ( 1.20 )`, `Add 0.60$`,
 *  `You will get 0.32$` — as `$0.20`. */
function priceIn(text: string): string | null {
  const found =
    /(?:sell\s*price|price)\s*[:(]?\s*\$?\s*(\d+(?:\.\d+)?)/i.exec(text) ??
    /(\d+(?:\.\d+)?)\s*(?:\$|usd)/i.exec(text) ??
    /\$\s*(\d+(?:\.\d+)?)/.exec(text);
  if (!found) return null;
  const value = Number(found[1]);
  return Number.isFinite(value) ? `$${value.toFixed(2)}` : null;
}

/** How long the buyer says it will take to confirm: `wait time: 18 hrs`, `after 21600 seconds`. */
function confirmsIn(text: string): string | null {
  const hours = /wait\s*time[^\d]*(\d+)\s*(?:hrs?|hours?)/i.exec(text);
  if (hours) return `${Number(hours[1])}h`;
  const seconds = /after\s+(\d+)\s*seconds?/i.exec(text);
  if (seconds) {
    const total = Number(seconds[1]);
    if (total >= 3600) return `${Math.round(total / 3600)}h`;
    return `${Math.max(1, Math.round(total / 60))}m`;
  }
  const minutes = /(\d+)\s*(?:mins?|minutes?)/i.exec(text);
  if (minutes) return `${Number(minutes[1])}m`;
  return null;
}

/** The country a buyer names in words beside its flag: `🌍 | Thailand 🇹🇭`. */
function countryIn(text: string): string | null {
  const named = /\|\s*([A-Z][A-Za-z .'-]{2,30}?)\s*(?:[\u{1F1E6}-\u{1F1FF}]{2}|$)/u.exec(text);
  return named ? named[1].trim() : null;
}

const line = (
  side: ChatSide,
  kind: ChatKind,
  emoji: string,
  text: string,
  tone: ChatTone,
  original: string,
  extra: Partial<ChatLine> = {},
): ChatLine => ({ side, kind, emoji, text, tone, original, ...extra });

/** What we sent. */
function ours(text: string, original: string): ChatLine {
  const trimmed = text.trim();
  if (/^«\s*login code\s*»$/i.test(trimmed) || /^\d{4,8}$/.test(trimmed))
    return line("out", "code", "🔑", "Login code", "info", "«login code» — never shown, never written down");
  if (/^\/\w+/.test(trimmed)) return line("out", "command", "", trimmed.split(/\s+/)[0], "neutral", original);
  if (/^\+?\d[\d\s-]{7,}\d$/.test(trimmed))
    return line("out", "number", "📱", trimmed, "info", original);
  return line("out", "text", "", clip(trimmed, 48), "neutral", original);
}

/** What the buyer said. Refusals are read before confirmations: TG GET refuses by editing its
 *  own receipt, so a refusal can still carry the words *Account received* above it. */
function theirs(text: string, original: string): ChatLine {
  const t = text;
  if (/rejected\s+due\s+to\s+spam|refused\s+as\s+spam|\bspam\b/i.test(t))
    return line("in", "refusal", "🚫", "Refused — spam", "bad", original);
  // BOT - STAR's refusal uses the one word its credit does — *confirmed* — so it is read before
  // anything that could take it for a credit. It was drawn as a green Paid (§271).
  if (/cannot\s+be\s+confirmed/i.test(t))
    return line("in", "refusal", "🚫", "Refused — bot session gone", "bad", original);
  // TG GET's short form, with no reason, is a refusal (`buyer_messages._TGGET_CANNOT_VERIFY`);
  // with the active-session reason it is our live session, read further down.
  if (/cannot\s+verify\s+the\s+number/i.test(t) && !/active\s+session/i.test(t))
    return line("in", "refusal", "🚫", "Refused — could not verify", "bad", original);
  // An expiry gives its reason on a line of its own — *Reason: Number deleted or withdrawn* — so
  // it is read before the words that reason quotes, or it read as *Deleted* (§271).
  if (/verification\s+expired|nothing\s+was\s+added/i.test(t))
    return line("in", "refusal", "⌛", "Expired — nothing added", "bad", original);
  if (/\bfroze(n)?\b|\bfreeze\b/i.test(t)) return line("in", "refusal", "❄️", "Frozen — no pay", "bad", original);
  if (/\bdeleted\b|withdrawn/i.test(t)) return line("in", "refusal", "🗑️", "Deleted — no pay", "bad", original);
  if (/already\s+(exists|registered)/i.test(t))
    return line("in", "duplicate", "🙅", "Already has this number", "neutral", original);
  if (/capacity.*full|country\s+is\s+full|country.*closed/i.test(t)) {
    const country = countryIn(t);
    return line("in", "full", "🚧", country ? `${country} is full` : "This country is full", "warn", original);
  }
  // TG-LioN *asks for* the cloud password and goes on if it is given one; the others refuse
  // until two-step is switched off. Two different answers, and the difference is the decision
  // (`buyer_messages._TGLION_TWO_STEP` against `_TWO_STEP_REFUSED`) — it read as the second.
  if (/send\s+password/i.test(t))
    return line("in", "text", "🔐", "Asks for the 2FA password", "warn", original);
  if (/two[\s-]*step|cloud\s+password/i.test(t))
    return line("in", "text", "🔐", "Wants two-step removed", "warn", original);
  if (/active\s+session|wait\s+24\s+hours/i.test(t))
    return line("in", "text", "👥", "Another device is on it — 24h", "warn", original);
  // TG GET shuts the *seller* out, not the number, and says until when on its second line —
  // the one fact worth keeping from it, and the bubble showed only the first (§271).
  if (/\bbanned\b/i.test(t)) {
    const until = /ban\s+will\s+end\s+in\s*:?\s*([^\n]+)/i.exec(t)?.[1]?.trim();
    return line(
      "in",
      "text",
      "📵",
      until ? `Banned until ${until}` : "Banned for a while — too many code requests",
      "bad",
      original,
    );
  }
  if (/maintenance/i.test(t)) return line("in", "text", "🛠️", "Under maintenance", "warn", original);
  if (/congrat|has\s+been\s+verified|confirmed|\badd\s+\d/i.test(t)) {
    const price = priceIn(t);
    return line("in", "paid", "🎉", price ? `Paid ${price}` : "Paid", "good", original, { price });
  }
  if (/account\s+(is\s+)?received|received!/i.test(t)) {
    const price = priceIn(t);
    const wait = confirmsIn(t);
    return line("in", "receipt", "✅", "Account received", "good", original, {
      price,
      confirmsIn: wait,
    });
  }
  if (/send\s+code|code\s+sent\s+to|enter\s+the\s+code|send\s+the\s+code/i.test(t))
    return line("in", "ask-code", "🔑", "Send the code", "info", original);
  if (/send\s+(a\s+|your\s+)?phone\s+number|send\s+the\s+default\s+account|send\s+(a|the|your)\s+number|welcome/i.test(t))
    return line("in", "ask-number", "📲", "Send a number", "neutral", original);
  if (/please\s+wait|processing|checking\s+code|one\s+moment/i.test(t))
    return line("in", "wait", "⏳", "Please wait…", "neutral", original);
  const first = t.split("\n").find((part) => part.trim()) ?? t;
  return line("in", "text", "", clip(first, 60), "neutral", original);
}

/** What the app itself noted as the run went. */
function note(text: string, original: string): ChatLine {
  const t = text;
  const devices = /(\d+)\s+other device\(s\) signed in/i.exec(t);
  if (devices)
    return line("note", "text", "👥", `${devices[1]} other device${devices[1] === "1" ? "" : "s"} on it — left alone`, "neutral", original);
  if (/code was (already )?in the account's chat/i.test(t)) return line("note", "text", "📨", "Code found in the account's chat", "good", original);
  const holding = /login code received; holding it ([\d.]+)s/i.exec(t);
  if (holding) return line("note", "text", "⏱️", `Code in hand — holding ${holding[1]}s`, "info", original);
  if (/^login code received$/i.test(t.trim())) return line("note", "text", "📨", "Code in hand", "good", original);
  if (/will not credit until the account is signed out/i.test(t))
    return line("note", "text", "🚪", "Signing out for the buyer", "info", original);
  if (/nothing was handed over — moving on/i.test(t)) return line("note", "text", "↪️", "Nothing handed over — next number", "neutral", original);
  if (/the run stops/i.test(t)) return line("note", "text", "🛑", "The run stops here", "bad", original);
  const quiet = /no reply within (\d+)s/i.exec(t);
  if (quiet) return line("note", "text", "⌛", `No reply in ${quiet[1]}s`, "warn", original);
  if (/not sending login codes|sms delivery/i.test(t)) return line("note", "text", "📵", "The code goes by SMS — not here", "warn", original);
  // A read that failed knows nothing about what arrived, and the server says so instead of
  // concluding *no code* from it (§241); drawn as the empty chat, the bubble drew that very
  // conclusion, and the fix it names — the account's exit — was left in the hover (§271).
  if (/could not be read/i.test(t))
    return line("note", "text", "📡", "Couldn't read the account's chat", "warn", original);
  if (/service chat .*(empty|unreadable)|no login code has ever been delivered/i.test(t))
    return line("note", "text", "📭", "No code in the account's chat", "warn", original);
  const silent = /nothing reached this account's Telegram in the (\d+)s/i.exec(t);
  if (silent) return line("note", "text", "📭", `No code after ${silent[1]}s`, "warn", original);
  if (/no login code arrived/i.test(t)) return line("note", "text", "📭", "No login code arrived", "warn", original);
  if (/could not connect through its exit/i.test(t)) return line("note", "text", "🔌", "Couldn't sign in to the account", "bad", original);
  if (/buyer has not said it has the number/i.test(t)) return line("note", "text", "✋", "Buyer never took the number", "warn", original);
  if (/a login code was already submitted/i.test(t)) return line("note", "text", "🔁", "Code already sent — not again", "neutral", original);
  if (/cancelled while holding the login code/i.test(t)) return line("note", "text", "✋", "Stopped before the code went", "warn", original);
  if (/stored secret/i.test(t)) return line("note", "text", "🔐", "Buyer wants a password", "warn", original);
  const pressed = /pressed '([^']+)'/i.exec(t);
  if (pressed) return line("note", "text", "👆", `Pressed “${clip(pressed[1], 24)}”`, "neutral", original);
  // Both carry the whole number — the rehearsal names the one it would have sent, a hand note
  // is often the buyer's own confirmation pasted in — and both were drawn unmasked (§271).
  if (/^dry run/i.test(t))
    return line("note", "text", "🧪", clip(t.replace(/^dry run —\s*/i, "Rehearsal: "), 48), "neutral", original);
  if (/^run failed/i.test(t)) return line("note", "text", "💥", "The run failed", "bad", original);
  if (/^note:\s*/i.test(t))
    return line("note", "text", "📝", clip(t.replace(/^note:\s*/i, ""), 48), "neutral", original);
  // Not `/session/` alone: "the account's session is no longer registered" and "its session
  // file was locked" are failures, and drew as a successful sign-out.
  if (/^signed out\b|session (deleted|preserved)/i.test(t)) return line("note", "text", "🔐", "Signed out — session preserved", "info", original);
  return line("note", "text", "ℹ️", clip(t, 56), "neutral", original);
}

/** One transcript line, read as a chat line. `own` is this account's number as the list masks
 *  it (`LiveOffer.phone_masked`); given, a buyer's line that names a different number says so. */
export function readMessage(entry: { direction: string; text: string }, own?: string | null): ChatLine {
  const text = entry.text ?? "";
  // Exactly as the buyer or the app wrote it, numbers whole (the operator, 2026-11-18).
  const original = text.trim();
  if (entry.direction === "out") return ours(text, original);
  if (entry.direction === "in") {
    const read = theirs(text, original);
    // The run logs every reply it hears into the transcript of the account it is on, and only
    // then asks whose number the reply names (`selling.py`, `_note_event`) — so TG-LioN's
    // *Congrats +<the number before> Add 1$* routinely lands in this one's wait. Drawn as this
    // account's own green Paid, it contradicted the sticker beside it (§271).
    const named = own ? numberIn(text) : null;
    // `own` is the whole number from a server that sends it, the masked one from an older one.
    const another =
      named && own && (own.includes("…") ? maskNumber(named) !== own : named !== own.replace(/\D/g, ""));
    if (named && another)
      return { ...read, kind: "text", emoji: "↪️", tone: "neutral", text: `About +${named} — ${read.text}`, about: `+${named}` };
    return read;
  }
  return note(text, original);
}
