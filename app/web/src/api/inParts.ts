/**
 * One act over any number of ticked rows.
 *
 * A request takes 500 numbers (`BulkAction.phones`), and a tab can show more rows than that. More
 * than 500 ticked were refused whole, and nothing was done (`todo.md` §53, 13). They go in parts
 * now, one after another, and the answers are added up.
 */

/** The most numbers one request takes. A test reads the server's own figure beside it. */
export const REQUEST_CAP = 500;

export function batches(phones: string[]): string[][] {
  const out: string[][] = [];
  for (let start = 0; start < phones.length; start += REQUEST_CAP)
    out.push(phones.slice(start, start + REQUEST_CAP));
  return out;
}

type Answer = { changed: number; skipped: { phone: string; reason: string }[] };

/** Send `phones` in parts. A first part that is refused is the caller's error, as one request's
 *  is. After that something has been done, so a part that fails stops the rest, and every number
 *  not done comes back under `skipped` with the reason, instead of an error that hides the others. */
export async function sendInParts<T extends Answer>(
  phones: string[],
  send: (part: string[]) => Promise<T>,
): Promise<T> {
  const parts = batches(phones);
  const total = await send(parts[0] ?? []);
  for (let at = 1; at < parts.length; at += 1) {
    try {
      const answer = await send(parts[at]);
      total.changed += answer.changed;
      total.skipped.push(...answer.skipped);
    } catch (error) {
      const why = error instanceof Error ? error.message : String(error);
      const left = parts.slice(at).flat();
      total.skipped.push(...left.map((phone) => ({ phone, reason: `Not sent, or not answered: ${why}` })));
      break;
    }
  }
  return total;
}
