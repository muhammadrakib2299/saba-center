/**
 * A row key that cannot repeat, for a table whose rows have no id of their own. Each row
 * object gets its base key; a base already taken gets `#2`, `#3`… in list order. Build it
 * over the rows the table draws, so a row keeps its key while the list is unchanged.
 */
export function uniqueKeys<T extends object>(rows: readonly T[], base: (row: T) => string): (row: T) => string {
  const keys = new WeakMap<T, string>();
  const seen = new Map<string, number>();
  for (const row of rows) {
    const key = base(row);
    const count = (seen.get(key) ?? 0) + 1;
    seen.set(key, count);
    keys.set(row, count === 1 ? key : `${key}#${count}`);
  }
  return (row) => keys.get(row) ?? base(row);
}
