/** The words and the ticks of the *For sale, and a buyer has it* dialog (D263). */

export type BuyerAnswer = "aside" | "keep";

export function bannerWords(count: number): string {
  return count === 1 ? "A buyer already has 1 number for sale" : `Buyers already have ${count} numbers for sale`;
}

type Row = { phone: string; evidence: string };

/** One row as it was read: the number, and what the books said of it. */
export function rowKey(row: Row): string {
  return `${row.phone} ${row.evidence}`;
}

/** The rows an answer is about: those the list opened with, and what a person ticked or unticked
 *  since. A row that a later poll adds, or whose reason changed, arrives unticked: nobody has read
 *  it yet. */
export function tickedRows<T extends Row>(
  accounts: readonly T[],
  openedWith: ReadonlySet<string>,
  byHand: ReadonlyMap<string, boolean>,
): T[] {
  return accounts.filter((row) => byHand.get(rowKey(row)) ?? openedWith.has(rowKey(row)));
}

export function answeredWords(
  what: BuyerAnswer,
  result: { changed: readonly string[]; skipped: readonly { reason: string }[] },
): { title: string; hint: string } {
  const count = result.changed.length;
  if (!count && result.skipped.length) {
    return { title: what === "aside" ? "No number was set aside" : "No number was kept", hint: result.skipped[0].reason };
  }
  const numbers = `${count} number${count === 1 ? "" : "s"}`;
  const left = result.skipped.length ? `${result.skipped.length} left out: ${result.skipped[0].reason}` : null;
  return what === "aside"
    ? { title: `${numbers} set aside`, hint: left ?? "Release one by hand if its buyer gave it back" }
    : { title: `${numbers} kept for sale`, hint: left ?? "Asked again if a buyer says something else" };
}
