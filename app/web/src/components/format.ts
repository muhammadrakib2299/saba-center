/**
 * The two formatters every screen had its own copy of. Pure, so they can be pinned.
 */

/** A size in bytes, binary units: `—` when unknown, `512 B`, `1.5 KB`, `2.0 MB`. */
export function bytes(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return "—";
  if (n < 1024) return `${n} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let value = n / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(1)} ${units[unit]}`;
}

/** A span of seconds in words: `45s`, `3 min`, `1.5 hours`, `2 days`. */
export function duration(seconds: number): string {
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} min`;
  const [size, one, many] = seconds < 86_400 ? [3600, "hour", "hours"] : [86_400, "day", "days"];
  const rounded = Math.round((seconds / size) * 10) / 10;
  const shown = Number.isInteger(rounded) ? rounded : rounded.toFixed(1);
  return `${shown} ${rounded === 1 ? one : many}`;
}

/** `26 Dec 2026` — the day a row happened, unambiguous about the month. */
export function dayLabel(value: string): string {
  return new Date(value).toLocaleDateString("en-GB", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
}

/** `13:59` — 24-hour, because a sale at 01:12 and one at 13:12 are different sales. */
export function timeLabel(value: string): string {
  return new Date(value).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
}

/** `26 Dec 2026, 13:59`, in this PC's time — the one way a whole moment is written. It was
 *  written in three, and in UTC in the middle of the server's sentences (`pcTime`). */
export function momentLabel(value: string | number | Date | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const when = new Date(value);
  if (Number.isNaN(when.getTime())) return "—";
  const iso = when.toISOString();
  return `${dayLabel(iso)}, ${timeLabel(iso)}`;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const LONG_UTC = /\b(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?: UTC|Z)/g;
const SHORT_UTC = /\b(\d{2}) ([A-Z][a-z]{2}) (\d{2}):(\d{2})(?: UTC|Z)/g;

/** The server's sentence with its times in this PC's time. The server does not know which that is,
 *  so it writes UTC and says so: `2026-12-26 14:05 UTC`, or `26 Dec 14:05 UTC` for a time that is
 *  near, which has no year and is taken as the nearest one. A time without a day is left alone. */
export function pcTime(sentence: string, now: number = Date.now()): string {
  return sentence
    .replace(LONG_UTC, (_whole, year, month, day, hour, minute) =>
      momentLabel(Date.UTC(+year, +month - 1, +day, +hour, +minute)),
    )
    .replace(SHORT_UTC, (whole, day, month, hour, minute) => {
      const index = MONTHS.indexOf(month);
      if (index < 0) return whole;
      const thisYear = new Date(now).getUTCFullYear();
      const near = [thisYear - 1, thisYear, thisYear + 1]
        .map((year) => Date.UTC(year, index, +day, +hour, +minute))
        .sort((a, b) => Math.abs(a - now) - Math.abs(b - now))[0];
      return momentLabel(near);
    });
}

/** `text` without `name` at its start (and the verb after it) or after a preposition. */
function withoutName(text: string, name: string): string {
  const lower = text.toLowerCase();
  const key = name.toLowerCase();
  if (lower.startsWith(`${key} `)) {
    const rest = text.slice(name.length + 1);
    const verb = ["is ", "has ", "was "].find((word) => rest.toLowerCase().startsWith(word));
    return verb ? rest.slice(verb.length) : rest;
  }
  for (const word of [" for ", " to ", " by ", " from "]) {
    const at = lower.indexOf(`${word}${key}`);
    if (at !== -1) return text.slice(0, at) + text.slice(at + word.length + name.length);
  }
  return text;
}

/**
 * The fact in a server's sentence, without its advice: "live runs are off for TG-LioN | API —
 * turn them on from the Buyers page" reads "Live runs are off" beside a buyer select that already
 * names TG-LioN. Cut at the first dash or semicolon, drop the names the screen already shows
 * (`drop`), no closing full stop, a capital first letter. The whole sentence belongs in a tooltip.
 */
export function shortReason(sentence: string, drop: string[] = []): string {
  // The first clause of the first sentence: a full stop counts only before a space and a capital,
  // so "$3.05" and "v0.1.0" stay whole.
  let text = sentence.split(/\s+[—–]\s+|;\s+|\.\s+(?=[A-Z])/)[0].trim();
  for (const name of drop.filter(Boolean)) text = withoutName(text, name);
  // An internal error code in brackets — (AUTH_KEY_UNREGISTERED) — is for the log, not the page.
  text = text.replace(/\s*\([A-Z][A-Z0-9_]{3,}\)\s*$/, "");
  text = text.replace(/[.\s]+$/, "");
  return text ? text[0].toUpperCase() + text.slice(1) : text;
}
