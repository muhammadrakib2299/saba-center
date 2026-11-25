/**
 * The vault's recovery key, in the words every screen that shows it uses (D112, D127, D239).
 *
 * Shown in two places — the first run's *Save your recovery key* (`Gate.tsx`) and an owner's
 * *Your new vault key* (`VaultKeyCard.tsx`) — and asked about in a third, when nobody has said
 * the newest one is saved. Pure, so the node tests hold the words.
 */

/** What the key is for, in one sentence: the help on the screens that show it. */
export const RECOVERY_NOTE =
  "It opens this installation's encrypted store when no password can, and a backup on a new PC.";

/** The day a key was made, as the screens and its file say it. */
export function madeOnDay(when: Date, locale?: string): string {
  return when.toLocaleDateString(locale, { day: "numeric", month: "long", year: "numeric" });
}

/**
 * The line under *Recovery key not saved* (D239): which key, by the day it was made, so a person
 * holding a printout or a file can tell whether theirs is the one asked about. `madeAt` is the
 * session's `recovery_key_unsaved`; a moment that cannot be read is said without a day.
 */
export function unsavedKeyLead(madeAt: string | null | undefined, locale?: string): string {
  const when = madeAt ? new Date(madeAt) : null;
  if (!when || Number.isNaN(when.getTime())) {
    return "The last one made was not marked saved, and it is not shown again.";
  }
  return `The one made on ${madeOnDay(when, locale)} was not marked saved, and it is not shown again.`;
}
