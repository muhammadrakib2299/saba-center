/**
 * The ID a batch goes by (D270): five digits, unique, and the same on every screen, in every file
 * and in every answer of the server. The rule is `app/server/domain/batches.py`'s, and
 * `tests/test_a_batch_is_named_by_five_digits_everywhere.py` holds the two together.
 *
 * An import's own row number stays what the app asks and links by (`?import=2`); this is what a
 * person reads.
 */
const FIRST_BATCH = 10_000;

export function batchId(importId: number | string): string {
  const row = Number(importId);
  return Number.isInteger(row) && row > 0 ? String(FIRST_BATCH + row) : String(importId);
}

/** `Batch 10002`, for a sentence or a chip. */
export function batchSaidAs(importId: number | string): string {
  return `Batch ${batchId(importId)}`;
}
