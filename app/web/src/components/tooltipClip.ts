/**
 * When a `whenClipped` tip stays shut.
 *
 * `whenClipped` is for a trigger whose tip only repeats it — a name that may be cut off. It
 * stays shut while the text is shown whole *and* the tip says nothing more. A shortened server
 * reason is rarely cut off, but its tip holds the sentence it was cut from, so that tip opens.
 * A tip that is not plain text keeps the old rule: shut unless the trigger is cut.
 */
export function staysShut(whenClipped: boolean, clipped: boolean, tip: unknown, shown: string): boolean {
  if (!whenClipped || clipped) return false;
  if (typeof tip !== "string") return true;
  return same(tip) === same(shown);
}

const same = (text: string) => text.replace(/\s+/g, " ").trim().toLowerCase();
