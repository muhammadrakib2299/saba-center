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
