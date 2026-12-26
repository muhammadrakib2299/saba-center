/**
 * An account's note, read short (§267).
 *
 * Asked 2026-09-18, from `/inventory`: *"every table had Note column — there showing note, but
 * the note text are too much long, too much big text like paragraph … make all note shortly
 * with meaningful"*. Measured on the laptop first: 2,258 accounts carry a note, and **2,214** of
 * them are the same 55-character sentence — *Telegram answered dead: Telegram holds no
 * authorisation* — while the longest runs to 384 characters over five lines, one of which (a
 * rebuilt sidecar's) is 235 on its own.
 *
 * **The note is not rewritten.** Every line the app writes is a record — the buyer's own words,
 * Telegram's own sentence, the date it happened — and some of them are evidence (**D62**,
 * **§207**). So the note keeps every word, the edit box and the drawer still show all of it, and
 * this is how a *table cell* reads it: each line the app wrote becomes a short dated tag —
 * *Dead · not signed in*, *2FA reset → 25 Sep*, *Cleared · 3 chats*, *TG-LioN: duplicate* —
 * with the whole line on the hover. A line the operator typed is theirs, and is shown as typed.
 *
 * **Every shape here is one the server writes**, and `tests/test_a_note_is_read_short.py` holds
 * the two sides together: a writer that changes its words turns that test red rather than
 * quietly turning its lines back into paragraphs.
 */

export type NoteTone = "good" | "warn" | "bad" | "info" | "neutral";

export type NoteLine = {
  /** The line exactly as the note holds it. */
  full: string;
  /** What the cell prints. */
  short: string;
  /** When it happened, as a day — `18 Sep` — for a dated line. */
  day: string | null;
  /** The same moment for ordering, newest first. */
  at: number | null;
  tone: NoteTone;
  /** A line the operator wrote, not one the app did. Shown as written. */
  typed: boolean;
};

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** `2026-09-18` → `18 Sep`, for a line that names a date and no time. The year is the one the
 *  operator is living in; a note is recent. */
function dayOf(iso: string): string {
  const [, month, day] = iso.split("-").map(Number);
  return `${day} ${MONTHS[month - 1] ?? ""}`.trim();
}

/** The day a moment fell on **here** — the operator's calendar, which every other date on the
 *  row is printed in. The stamps are UTC, so read as written a line from 20:30Z carried the day
 *  before for anyone east of Greenwich: six hours of every day, on this installation (§271). */
function localDay(at: number): string {
  const when = new Date(at);
  return `${when.getDate()} ${MONTHS[when.getMonth()]}`;
}

/** When Telegram says a password reset completes — `17 Sep 08:05Z`, the writer's UTC — as a day
 *  on the same calendar. The year is the stamp's, or the next one when the month has wrapped. */
function completesOn(day: string, month: string, time: string | undefined, stamp: string): string {
  const index = MONTHS.findIndex((name) => name.toLowerCase() === month.toLowerCase());
  if (index < 0 || !time) return `${Number(day)} ${month}`;
  const [year, stampMonth] = stamp.split("-").map(Number);
  const [hours, minutes] = time.split(":").map(Number);
  return localDay(Date.UTC(index + 1 < stampMonth ? year + 1 : year, index, Number(day), hours, minutes));
}

/** At most `max` characters, on a word boundary, with an ellipsis only when something went.
 *
 *  The one copy: `features/inventory/chat.ts` imports it rather than keeping its own (§271). */
export function clip(text: string, max: number): string {
  const flat = text.replace(/\s+/g, " ").trim();
  if (flat.length <= max) return flat;
  const cut = upTo(flat, max);
  const space = cut.lastIndexOf(" ");
  return `${(space > max * 0.6 ? cut.slice(0, space) : cut).replace(/[\s,;:—-]+$/, "")}…`;
}

let graphemes: Intl.Segmenter | null | undefined;

/** The longest start of `text`, at most `max` UTF-16 units, that ends between two whole
 *  characters as the eye counts them. A bare `slice` counts units, so an emoji on the edge lost
 *  its second half and drew as `�` (§271) — and the buyers write flags, two characters that
 *  draw as one. */
function upTo(text: string, max: number): string {
  if (graphemes === undefined)
    graphemes = typeof Intl !== "undefined" && "Segmenter" in Intl ? new Intl.Segmenter(undefined, { granularity: "grapheme" }) : null;
  if (graphemes === null) {
    const cut = text.slice(0, max);
    return /[\uD800-\uDBFF]$/.test(cut) ? cut.slice(0, -1) : cut;
  }
  let end = 0;
  for (const { segment } of graphemes.segment(text)) {
    if (end + segment.length > max) break;
    end += segment.length;
  }
  return text.slice(0, end);
}

/** A buyer's own sentence, taken off the end of a line: ` — "👎 Number already exists"`. */
const QUOTED = /\s+—\s+"[^"]*"\s*$/;

/** Telegram's reason for a refusal, in two or three words. */
function telegramReason(detail: string): string {
  const text = detail.toLowerCase();
  if (!text) return "";
  if (text.includes("no authorisation") || text.includes("no authorization")) return "not signed in";
  if (/auth[_ ]?key.*(unregistered|not registered)|key is not registered/.test(text)) return "key revoked";
  if (text.includes("banned")) return "banned";
  if (text.includes("deactivated") || text.includes("deleted")) return "deleted";
  if (text.includes("frozen")) return "frozen";
  if (text.includes("revoked")) return "revoked";
  return clip(detail, 24);
}

/** A number of things, said the way the cell says it: `3 chats`, `1 chat`. */
const count = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** What a clear did, in the few words that matter: `Cleared · 3 chats, 15 contacts`. */
function cleared(detail: string): { short: string; tone: NoteTone } {
  if (/nothing was left to clear/i.test(detail)) return { short: "Cleared · already clean", tone: "good" };
  if (/no longer signed in/i.test(detail)) return { short: "Clear · session gone", tone: "bad" };
  const parts: string[] = [];
  const chats = /(\d+) chat\(s\) cleared/.exec(detail);
  const contacts = /(\d+) contact\(s\) removed/.exec(detail);
  const photos = /(\d+) photo\(s\) deleted/.exec(detail);
  if (chats && Number(chats[1]) > 0) parts.push(count(Number(chats[1]), "chat"));
  if (contacts && Number(contacts[1]) > 0) parts.push(count(Number(contacts[1]), "contact"));
  if (photos && Number(photos[1]) > 0) parts.push(count(Number(photos[1]), "photo"));
  const partly = /could not do:/i.test(detail);
  const what = parts.slice(0, 2).join(", ");
  if (partly) return { short: `Cleared partly${what ? ` · ${what}` : ""}`, tone: "warn" };
  return { short: what ? `Cleared · ${what}` : "Cleared", tone: "good" };
}

/** What a buyer's answer came to, from the words `outcomes.note_line` writes after its name. */
function buyerSaid(buyer: string, words: string): { short: string; tone: NoteTone } {
  const text = words.replace(QUOTED, "").trim();
  const name = clip(buyer.replace(/\s*\|\s*API$/i, ""), 12);
  const left = /(\d+) buyers? left to try/.exec(text);
  if (/seen it before|^already sent/i.test(text)) {
    if (left) return { short: `${name}: duplicate · ${left[1]} left`, tone: "neutral" };
    if (/every buyer/i.test(text)) return { short: `${name}: duplicate · no buyer left`, tone: "warn" };
    if (/nobody else prices/i.test(text)) return { short: `${name}: duplicate · sole buyer`, tone: "warn" };
    if (/by hand only/i.test(text)) return { short: `${name}: duplicate · by hand only`, tone: "warn" };
    return { short: `${name}: duplicate`, tone: "neutral" };
  }
  if (/stopped taking this country/i.test(text)) return { short: `${name}: country full`, tone: "warn" };
  if (/session was still live/i.test(text)) return { short: `${name}: blocked · our session live`, tone: "warn" };
  if (/under maintenance/i.test(text)) return { short: `${name}: maintenance`, tone: "neutral" };
  if (/join its channel/i.test(text)) return { short: `${name}: join its channel`, tone: "warn" };
  if (/spam-limited/i.test(text)) return { short: `${name}: spam-limited`, tone: "bad" };
  if (/frozen/i.test(text)) return { short: `${name}: frozen`, tone: "bad" };
  if (/account is deleted/i.test(text)) return { short: `${name}: deleted`, tone: "bad" };
  if (/cloud password/i.test(text)) return { short: `${name}: 2FA in the way`, tone: "warn" };
  return { short: `${name}: ${clip(text, 24)}`, tone: "neutral" };
}

/** One line of a note, read. */
export function readLine(line: string): NoteLine {
  const full = line.trim();
  const base = { full, day: null as string | null, at: null as number | null, typed: false };

  // ---- dated: `2026-09-18 10:45Z — <what>` — every line the app appends as it happens
  const dated = /^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2})Z\s+—\s+(.*)$/.exec(full);
  if (dated) {
    const [, date, time, body] = dated;
    const at = Date.parse(`${date}T${time}:00Z`);
    const stamped = { ...base, day: localDay(at), at };

    if (/^Import: saved at the cloud-password wall/i.test(body))
      return { ...stamped, short: "Password wall · never signed in", tone: "warn" };
    // A password the registrator kept: parked in 2FA Waiting at import, nothing dialled
    // (todo.md §3). Without this it read as a buyer called "Import" — *Import: 2FA in the way*.
    if (/^Import: a cloud password is set/i.test(body))
      return { ...stamped, short: "2FA · password not handed over", tone: "warn" };

    const cloud = /^Cloud password: (.*)$/i.exec(body);
    if (cloud) {
      const said = cloud[1];
      // Telegram stopped the session at its password step — once filed dead (todo.md §2a).
      if (/stopped at the password step/i.test(said))
        return {
          ...stamped,
          short: /no password is held/i.test(said) ? "Stopped at 2FA · no password" : "Stopped at 2FA · password held",
          tone: "warn",
        };
      if (/switched off/i.test(said)) return { ...stamped, short: "2FA found · auto-reset off", tone: "warn" };
      if (/already queued/i.test(said)) return { ...stamped, short: "2FA found · reset already queued", tone: "warn" };
      if (/found on the row/i.test(said)) return { ...stamped, short: "2FA found · moved to Waiting", tone: "warn" };
      if (/found at verification/i.test(said)) return { ...stamped, short: "2FA found · reset queued", tone: "warn" };
      const done = /completes (\d{1,2}) (\w{3})(?: (\d{2}:\d{2})Z)?/i.exec(said);
      if (/reset asked/i.test(said))
        return {
          ...stamped,
          short: done ? `2FA reset → ${completesOn(done[1], done[2], done[3], date)}` : "2FA reset asked",
          tone: "info",
        };
      if (/removed/i.test(said)) return { ...stamped, short: "2FA removed · back in stock", tone: "good" };
      if (/refused|failed|could not/i.test(said)) return { ...stamped, short: `2FA reset refused`, tone: "bad" };
      return { ...stamped, short: `2FA · ${clip(said, 24)}`, tone: "info" };
    }

    const telegram = /^Telegram: (.*)$/i.exec(body);
    if (telegram) {
      if (/frozen/i.test(telegram[1])) return { ...stamped, short: "Frozen by Telegram", tone: "bad" };
      return { ...stamped, short: `Telegram: ${clip(telegram[1], 24)}`, tone: "neutral" };
    }

    const clear = /^Cleared: (.*)$/i.exec(body);
    if (clear) return { ...stamped, ...cleared(clear[1]) };

    const dead = /^Marked dead by [^:]+: no answer from Telegram in (\d+) days?, (\d+) attempts?/i.exec(body);
    if (dead) return { ...stamped, short: `Dead · no answer in ${dead[1]}d`, tone: "bad" };

    if (/^Has no API credentials/i.test(body))
      return { ...stamped, short: "No API keys · can't dial", tone: "bad" };

    const spam = /^(.+?) refused this number as spam after the hand-over/i.exec(body);
    if (spam) return { ...stamped, short: `${clip(spam[1].replace(/\s*\|\s*API$/i, ""), 12)}: spam · sale void`, tone: "bad" };

    const said = /^([^:]{1,40}): (.*)$/.exec(body);
    if (said) return { ...stamped, ...buyerSaid(said[1], said[2]) };

    return { ...stamped, short: clip(body, 30), tone: "neutral" };
  }

  // ---- undated lines the app writes, and keeps one of
  const answered = /^Telegram answered (\w+)(?::\s*(.*))?$/i.exec(full);
  if (answered) {
    const verdict = answered[1].toLowerCase();
    const reason = telegramReason(answered[2] ?? "");
    const word = verdict.charAt(0).toUpperCase() + verdict.slice(1);
    return { ...base, short: reason && reason !== verdict ? `${word} · ${reason}` : word, tone: "bad" };
  }

  const rebuilt = /^Sidecar rebuilt on import \((\d{4}-\d{2}-\d{2})\).*?api_id (\d+)/i.exec(full);
  if (rebuilt)
    return {
      ...base,
      day: dayOf(rebuilt[1]),
      at: Date.parse(`${rebuilt[1]}T00:00:00Z`),
      short: `Sidecar rebuilt · api_id ${rebuilt[2]}`,
      tone: "info",
    };

  const before = /^Handed over before: (.*?)\.?\s*Imported again (\d{4}-\d{2}-\d{2})\.?$/i.exec(full);
  if (before) {
    const history = before[1];
    // `importing._note_prior_handover` says *refused it*, or *refused it as frozen* — and a
    // freeze read past as *Sold before · $0.60* whenever a sale stood beside it (§271).
    const refused = /(.+?) refused it(?: as (\w+))? on/i.exec(history);
    const credited = /(.+?) credited it on/i.exec(history);
    const sale = /a sale of \$([\d.]+)/i.exec(history);
    const short = refused
      ? `${refused[2] ? `${refused[2].charAt(0).toUpperCase()}${refused[2].slice(1).toLowerCase()}` : "Refused"} before · ${clip(refused[1].replace(/\s*\|\s*API$/i, ""), 12)}`
      : credited
        ? `Sold before · ${clip(credited[1].replace(/\s*\|\s*API$/i, ""), 12)} paid`
        : sale && Number(sale[1]) > 0
          ? `Sold before · $${sale[1]}`
          : // $0.00 is a sale whose buyer named no amount, not a sale for nothing.
            sale
            ? "Sold before"
            : "Handed over before";
    return {
      ...base,
      day: dayOf(before[2]),
      at: Date.parse(`${before[2]}T00:00:00Z`),
      short,
      tone: refused ? "bad" : "warn",
    };
  }

  // ---- anything else is the operator's own
  return { ...base, short: full, tone: "neutral", typed: true };
}

/** A whole note, read: the operator's own lines first, as written, then what the app wrote,
 *  newest first. Empty lines are not lines. */
export function readNote(note: string | null | undefined): NoteLine[] {
  const lines = (note ?? "")
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map(readLine);
  const typed = lines.filter((line) => line.typed);
  // Newest first. An undated line — Telegram's verdict, the line that says *why* a row is on
  // the Dead tab — is dated by its place: the app only appends it, so it is at least as new as
  // every dated line written above it, and newer on a tie. Read as undated it sorted as the
  // oldest of all, and on any row with two dated lines it fell under `+N more` (§271).
  let newest = 0;
  const machine = lines
    .map((line, index) => {
      if (line.at !== null) newest = Math.max(newest, line.at);
      return { line, index, at: line.at ?? newest };
    })
    .filter(({ line }) => !line.typed)
    .sort((a, b) => b.at - a.at || b.index - a.index)
    .map(({ line }) => line);
  return [...typed, ...machine];
}
