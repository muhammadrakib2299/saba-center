/**
 * A sale, in one vocabulary (D66).
 *
 * The Sales table and Inventory's Sold view are the same rows read from two directions, and
 * until §171 they used different words for the same facts: *Paid* was a state on one screen
 * and money on the other; a confirmed sale was *paid* here and *verified* there, a waiting one
 * *waiting* and *pending*; a source was *run · by hand · buyer's chat* on one and
 * `app · manual · buyer_history` — the database's own words — on the other; and a blocked
 * sale was *blocked* on one and *pending* on the other with *blocked · another device* two
 * cells to the right. Everything both screens say about a sale now comes from here.
 *
 * The words: **Quoted** and **Paid** are money; **Verified** is the state — *verified ·
 * waiting · blocked · refused*; *not stated* is a price the buyer never named; **Window** is
 * the buyer's own clock, counted down; **Source** is *run · by hand · buyer's chat*; **Sold**
 * is when — the day, the clock and how long ago, because two sales twenty hours apart both
 * read "1d ago".
 */

import { Countdown, useSecondClock } from "./clock";
import { Pill, RelativeTime, cx, dayLabel, timeLabel } from "./ui";
import { Tooltip } from "./tooltip";

/** The facts about a sale both screens carry, whatever row they sit on. */
export type SaleLike = {
  sold_at: string;
  verified_at: string | null;
  rejected_at: string | null;
  blocked_at: string | null;
  verification_deadline_at: string | null;
  /** What the sale earned — net of corrections where the row knows them. */
  price_cents: number;
  quoted_price_cents: number | null;
  /** The buyer confirmed without naming a figure: a zero that means *unknown*, not *nothing*. */
  unpriced: boolean;
};

export type VerifiedWord = "verified" | "refused" | "blocked" | "waiting";

/** Four states, because the fact has four.
 *
 *  **waiting**, not *pending*, at the operator's request (2026-09-10). The state is the buyer
 *  holding the account with its own clock running, and *waiting* is what a person calls that;
 *  *pending* is the database's word for it and reads like a job that might be stuck. The API
 *  still calls the filter `status=pending` — that is a contract, and nothing on screen says
 *  it. `Window`, one column to the right, is what is being waited on. */
export function verifiedWord(sale: SaleLike): VerifiedWord {
  if (sale.verified_at) return "verified";
  if (sale.rejected_at) return "refused";
  if (sale.blocked_at) return "blocked";
  return "waiting";
}

const VERIFIED_TONE: Record<VerifiedWord, "good" | "bad" | "warn"> = {
  verified: "good",
  refused: "bad",
  blocked: "warn",
  waiting: "warn",
};

/** What the stamp says. *Blocked* is the state's name and stays the API's; on screen it is
 *  **waiting 24h** (2026-11-18): TG GET's "active session … wait 24 hours" is the buyer
 *  re-checking a day later and paying then — 437 of the 457 such sales that ended on both
 *  connected accounts' record, every one exactly 24 hours on. Red said *failed*; it is not. */
const VERIFIED_LABEL: Record<VerifiedWord, string> = {
  verified: "verified",
  refused: "refused",
  blocked: "waiting 24h",
  waiting: "waiting",
};

function verifiedTitle(sale: SaleLike): string | undefined {
  switch (verifiedWord(sale)) {
    case "verified":
      return `The buyer confirmed the money on ${new Date(sale.verified_at as string).toLocaleString()}.`;
    case "refused":
      return `The buyer refused this sale on ${new Date(sale.rejected_at as string).toLocaleString()}. Nothing was credited and nothing will be — this is not waiting on anything.`;
    case "blocked":
      return `The buyer found another device signed in to this number (the registration tool's, as a rule — not this app's, which signed out at the receipt). It checks again 24 hours later and pays then${sale.verification_deadline_at ? `: by ${new Date(sale.verification_deadline_at).toLocaleString()}` : ""} — 437 of 457 such sales on the record were paid exactly then.`;
    default:
      return "Agreed, and still inside the buyer's verification window. Until the buyer confirms, a price is a promise.";
  }
}

/** The state, as the same stamp on every screen. */
export function VerifiedPill({ sale, size = "md" }: { sale: SaleLike; size?: "sm" | "md" }) {
  const word = verifiedWord(sale);
  return (
    <Tooltip tip={verifiedTitle(sale)}>
      <span>
        <Pill value={VERIFIED_LABEL[word]} kind="plain" size={size} tone={VERIFIED_TONE[word]} />
      </span>
    </Tooltip>
  );
}

/** Sorts a Window column by how much time is left — overdue first, then the most urgent.
 *  A verified sale sorts last: it no longer has a deadline worth watching. */
export function windowSort(sale: SaleLike): number {
  return sale.verified_at || !sale.verification_deadline_at
    ? Number.MAX_SAFE_INTEGER
    : Date.parse(sale.verification_deadline_at);
}

/** How a sale got onto the books, in the operator's words rather than the column's. */
export const SOURCE_WORD: Record<string, string> = {
  app: "run",
  manual: "by hand",
  buyer_history: "buyer's chat",
};

const SOURCE_TITLE: Record<string, string> = {
  app: "A run, or a hand sale made from this app.",
  manual: "Recorded by hand; the app was never in that conversation.",
  buyer_history:
    "Reconciliation read it back out of the buyer's own chat — it is on the books and stays there.",
};

export function sourceWord(source: string | null | undefined): string {
  return source ? (SOURCE_WORD[source] ?? source) : "";
}

/**
 * The buyer's own sentence, in one word — the word the buyer used.
 *
 * `raw_price_line` has carried what the bot actually said since P2, on **all 972** sales on
 * this installation, and it reached two places: the CSV export and a per-sale evidence
 * endpoint nothing links to. The Source column meanwhile printed how the sale got onto the
 * books, which on a reconciled page is *buyer's chat* on every row — a column of one repeated
 * answer, beside a fact nobody could see.
 *
 * Ordered, and **refusals first**: TG GET refuses by editing its own receipt, so the sentence
 * that says *rejected due to spam* still carries the words *Account received* above it, and
 * testing the confirmations first would read a refusal as a sale. The same rule the classifier
 * states for its own kinds (**B10**) — the order is in the code, not in a priority column.
 *
 * A sentence none of these match is not forced into one: its own opening words are shown with
 * the number and the money taken out, both of which have columns of their own two cells away.
 */
const SAID_WORD: [RegExp, string][] = [
  [/rejected\s+due\s+to\s+spam|refused\s+as\s+spam|\bspam\b\s*\+?\d/i, "spam"],
  [/\bfroze(n|s)?\b|\bfreeze\b/i, "frozen"],
  [/deleted\s+or\s+withdraw|\bdeleted\b/i, "deleted"],
  [/verification\s+expired|\bexpired\b/i, "expired"],
  [/(could|cannot|can'?t)\s+not?\s*verify|cannot\s+be\s+confirmed/i, "not verified"],
  [/session\s+with\s+the\s+number|session\s+has\s+been\s+removed/i, "session gone"],
  [/already\s+(exists|registered)/i, "duplicate"],
  [/two[\s-]*step/i, "two-step"],
  [/country\s+is\s+full|capacity\s+for\s+this\s+country/i, "country full"],
  [/has\s+been\s+verified/i, "verified"],
  [/\bconfirmed\b/i, "confirmed"],
  [/congrats|congratulations/i, "congrats"],
  // The receipt: the buyer has the account and its clock is running. Last of the positives,
  // so a message that somehow carried both a receipt and a credit reads as the credit — and
  // safely after the refusals above, because TG GET edits *over* its own receipt, leaving
  // "rejected due to spam" under the words "Account received".
  //
  // Without it the fallback below cut the sentence mid-word — the operator's own screen read
  // "Account Received compl" — which is the column saying something it does not mean.
  [/account\s+received|account\s+is\s+received/i, "account received"],
];

export function saidWord(said: string | null | undefined): string {
  const text = said?.trim();
  if (!text) return "";
  for (const [pattern, word] of SAID_WORD) if (pattern.test(text)) return word;
  return (
    text
      .replace(/\+?\d[\d\s-]{5,}/g, " ")
      .replace(/[\d.,]+\s*\$|\$\s*[\d.,]+/g, " ")
      .replace(/[^\p{L}\p{N}\s.,!?'-]/gu, " ")
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, 22) || "—"
  );
}

/**
 * What the buyer said, and how the sale reached the books.
 *
 * Two lines, because they are two different facts and the second one was the whole column
 * until now: the buyer's own word on top, the provenance — *run · by hand · buyer's chat* —
 * small and faint beneath it. Losing the provenance to make room would have lost the one thing
 * that tells a sale this app made from one it read back out of a chat.
 *
 * **Deliberately uncoloured.** The *Verified* column two cells left already stamps the state
 * in colour — verified, pending, blocked, refused — and a second colour system for the same
 * fact, one row apart, is two things to read where there was one. The words are the point
 * here; the hover carries the sentence they were shortened from.
 */
export function SaidCell({
  said,
  source,
}: {
  said: string | null | undefined;
  source: string | null | undefined;
}) {
  const word = saidWord(said);
  if (!word && !source) return <span className="text-faint">—</span>;
  return (
    <Tooltip tip={[said?.trim(), source ? SOURCE_TITLE[source] ?? source : null]
        .filter(Boolean)
        .join("\n\n")}>
      <span
        className="flex flex-col leading-tight"
      >
        {word ? (
          <span className="truncate text-sm text-ink">{word}</span>
        ) : (
          <span className="text-sm text-faint">nothing recorded</span>
        )}
        {source && <span className="truncate text-2xs text-faint">{sourceWord(source)}</span>}
      </span>
    </Tooltip>
  );
}

/** The old cell: how the sale reached the books, and nothing about what was said. Kept for
 *  callers that have no `said` to draw — the drawer's sale block is one. */
export function SourceCell({ source }: { source: string | null | undefined }) {
  if (!source) return <span className="text-faint">—</span>;
  return (
    <Tooltip tip={SOURCE_TITLE[source] ?? source}>
      <span className="text-sm text-muted">
        {sourceWord(source)}
      </span>
    </Tooltip>
  );
}

/** Did the buyer credit less than it quoted? A price never named is not a shortfall. */
export function underQuote(sale: SaleLike): boolean {
  return (
    !sale.unpriced &&
    sale.quoted_price_cents !== null &&
    sale.quoted_price_cents > 0 &&
    sale.price_cents < sale.quoted_price_cents
  );
}

/** "Nothing was said" is not "nothing was paid". */
export function NotStated() {
  return (
    <Tooltip tip="The buyer confirmed the sale without stating an amount, so no price was recorded. It is not zero — it is unknown.">
      <span
        className="font-mono text-faint"
      >
        not stated
      </span>
    </Tooltip>
  );
}

/** When: the day, the clock, and how long ago. "16h ago" alone is what the eye reads when
 *  scanning for the newest and useless for anything else — two sales twenty hours apart both
 *  read "1d ago", and a row cannot be matched against the buyer's own chat without a clock. */
export function WhenCell({ value }: { value: string }) {
  return (
    <Tooltip tip={new Date(value).toLocaleString()}>
      <span className="flex flex-col leading-tight">
        <span className="text-ink">{dayLabel(value)}</span>
        <span className="text-xs text-faint">
          <span className="font-mono tabular-nums">{timeLabel(value)}</span>
          {" · "}
          <RelativeTime value={value} />
        </span>
      </span>
    </Tooltip>
  );
}

/** What is left of the window the buyer named, counted down.
 *
 *  TG-Lion says "Country wait time: 6 hrs" and then either credits the account or marks it
 *  deleted; a sale still pending after that is the one that needs a person.
 *
 *  **A clock, ticking** (2026-09-18, at the operator's request): a sale inside its window reads
 *  `15:51:07` and the seconds run down, where it read `15h 51m left` and moved once a minute.
 *  The live half keeps its own time — `LiveWindow` asks the shared one-second clock — so a page
 *  no longer has to re-render its whole table to move one cell, and `nowMs` is gone from the
 *  callers. The ended, refused and blocked branches do not move, and do not ask. */
export function Window({ sale }: { sale: SaleLike }) {
  // A window that has ended says when, and how (§174). It read "—" for a verified or a
  // refused sale, and the operator asked for the time: "when rejected, when verified".
  if (sale.verified_at)
    return (
      <Ended
        at={sale.verified_at}
        word="verified"
        tone="text-good"
        title={`The buyer confirmed the money at ${new Date(sale.verified_at).toLocaleString()}.`}
      />
    );

  // A refusal ends the window. Counting down to a deadline for money the buyer has already
  // said is not coming is a false promise, and worse than the blocked case: blocked can still
  // pay once the other device is gone, refused never will.
  if (sale.rejected_at)
    return (
      <Ended
        at={sale.rejected_at}
        word="refused"
        tone="text-bad"
        title={`Refused on ${new Date(sale.rejected_at).toLocaleString()}. There is no window left to wait out.`}
      />
    );

  // Blocked takes precedence over the clock. The buyer found a live session on the number
  // (TG GET's "active session … wait 24 hours") and restarted its clock. That session is not
  // this app's — the app signs out seconds after the receipt, and the record proves it — it is
  // another device's, the registrator's as a rule, which the buyer's own login can only end
  // once it is a day old (D57).
  // The buyer found a live session on the number (TG GET's "active session … wait 24 hours")
  // and checks again a day later — its own login can end that other device only once it is a
  // day old (D57). It pays then, as a rule (437 of 457 on the record): so the window counts
  // down to the re-check, in the waiting colour, rather than reading *blocked* in red.
  if (sale.blocked_at) {
    return (
      <span className="flex flex-col leading-tight">
        {sale.verification_deadline_at ? (
          <LiveWindow sold_at={sale.blocked_at} deadline_at={sale.verification_deadline_at} />
        ) : (
          <span className="text-sm text-warn">re-checks after 24 h</span>
        )}
        <Tooltip tip="The buyer found another device signed in to this number and checks again 24 hours later; it pays then, as a rule.">
          <span className="text-xs text-faint">re-check · another device</span>
        </Tooltip>
      </span>
    );
  }

  if (!sale.verification_deadline_at)
    return (
      <Tooltip tip="This buyer named no window.">
        <span className="text-xs text-faint">
          no window
        </span>
      </Tooltip>
    );

  return <LiveWindow sold_at={sale.sold_at} deadline_at={sale.verification_deadline_at} />;
}

/** The half of *Window* that moves: the countdown, and the moment it runs out.
 *
 *  Its own component so that it alone asks the one-second clock. A sale crossing its deadline
 *  turns from the clock into *overdue* in the second it happens, not at the next minute. */
function LiveWindow({ sold_at, deadline_at }: { sold_at: string; deadline_at: string }) {
  const nowMs = useSecondClock();
  const deadline = Date.parse(deadline_at);
  const left = deadline - nowMs;
  const stamp = new Date(deadline_at).toLocaleString();

  // How much of the buyer's *own* window has gone: "overdue 7h" against TG-Lion's eighteen
  // hours and against TG GET's one hour are different situations. Measured from `sold_at`,
  // so it is the buyer's promise on its own scale rather than a fixed one.
  const opened = Date.parse(sold_at);
  const total = deadline - opened;
  const elapsed = total > 0 ? Math.min(1, Math.max(0, (nowMs - opened) / total)) : 1;

  if (left <= 0)
    return (
      <Tooltip tip={`The window closed at ${stamp} — ${duration(-left)} ago. Ask the buyer, or reconcile.`}>
        <span
          className="flex flex-col gap-[3px]"
        >
          <span className="text-sm font-semibold leading-none text-bad">
            overdue {duration(-left)}
          </span>
          <Bar fraction={1} tone="bad" />
        </span>
      </Tooltip>
    );

  // The last hour is amber: inside it, the buyer's answer is due any minute.
  const urgent = left < 3_600_000;
  return (
    <Tooltip tip={`The buyer's window closes at ${stamp} — ${duration(left)} from now.`}>
      <span className="flex flex-col gap-[4px]">
        <Countdown ms={left} tone={urgent ? "warn" : "neutral"} />
        {/* The words, once, for a screen reader: the clock face is hidden from it so it is not
            handed a new number every second. Minutes are precise enough to be told. */}
        <span className="sr-only">{duration(left)} left</span>
        <Bar fraction={elapsed} tone={urgent ? "warn" : "neutral"} live />
      </span>
    </Tooltip>
  );
}

/** A window that ended: the clock it ended at, in the state's colour, and the word with how
 *  long ago underneath — the same two-line shape as *Sold*, so the eye reads both the same way. */
function Ended({ at, word, tone, title }: { at: string; word: string; tone: string; title: string }) {
  return (
    <Tooltip tip={title}>
      <span className="flex flex-col leading-tight">
        <span className={cx("font-mono text-sm leading-none tabular-nums", tone)}>
          {dayLabel(at)} {timeLabel(at)}
        </span>
        <span className="text-xs text-faint">
          {word} · <RelativeTime value={at} />
        </span>
      </span>
    </Tooltip>
  );
}

/** How far through the buyer's window this sale is. Three pixels; the number above it is the
 *  fact, this is the proportion. A `live` bar glides between the clock's seconds instead of
 *  stepping, so the proportion creeps the way the clock above it counts.
 *
 *  **Scaled, not sized.** A transform is the compositor's to draw; a `width` changing every
 *  second — a new one-second transition each tick on every waiting row — laid out the whole
 *  table under it every frame, on pages of up to two thousand rows (§271). */
function Bar({
  fraction,
  tone,
  live = false,
}: {
  fraction: number;
  tone: "neutral" | "warn" | "bad";
  live?: boolean;
}) {
  return (
    <span className="block h-[3px] w-full overflow-hidden rounded-control bg-sunken" aria-hidden>
      <span
        className={cx(
          "block h-full w-full origin-left rounded-control",
          tone === "bad" ? "bg-bad" : tone === "warn" ? "bg-warn" : "bg-line-strong",
          live && "transition-transform duration-1000 ease-linear",
        )}
        style={{ transform: `scaleX(${Math.min(1, Math.max(0, fraction)).toFixed(4)})` }}
      />
    </span>
  );
}

/** A duration in the units people read clocks in: `48m`, `6h 48m`, `2d 4h`. Two units,
 *  largest first, and the second is dropped when it is zero. */
export function duration(ms: number): string {
  const minutes = Math.max(1, Math.round(ms / 60_000));
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) {
    const rest = minutes % 60;
    return rest ? `${hours}h ${rest}m` : `${hours}h`;
  }
  const days = Math.floor(hours / 24);
  const rest = hours % 24;
  return rest ? `${days}d ${rest}h` : `${days}d`;
}
