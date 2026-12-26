/**
 * What a key does to a table that is worked from the keyboard: j and k move the row, Enter opens
 * it, Escape lets it go.
 *
 * The table listens on the window. After *j*, Enter on a focused button opened a row in place of
 * pressing the button (`todo.md` §53, 18). Enter belongs to what has the focus, when that is
 * something Enter presses.
 */

export type RowKey = { move: number | null } | { open: number } | null;

const PRESSED_BY_ENTER = "button, a[href], summary, [role=button], [role=link], [role=menuitem], [role=tab], [role=option]";

/** Is this, or what it is in, something that Enter presses by itself? */
export function pressesItself(target: unknown): boolean {
  const element = target as { closest?: (selector: string) => unknown } | null;
  return typeof element?.closest === "function" && element.closest(PRESSED_BY_ENTER) !== null;
}

export function rowKey(
  key: string,
  at: { target: unknown; cursor: number | null; rows: number },
): RowKey {
  const { cursor, rows } = at;
  if (key === "j" || key === "ArrowDown") return rows > 0 ? { move: Math.min(rows - 1, (cursor ?? -1) + 1) } : null;
  if (key === "k" || key === "ArrowUp") return rows > 0 ? { move: Math.max(0, (cursor ?? 1) - 1) } : null;
  if (key === "Escape") return { move: null };
  if (key === "Enter" && cursor !== null && cursor < rows && !pressesItself(at.target)) return { open: cursor };
  return null;
}
