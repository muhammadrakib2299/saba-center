/**
 * What each version of Saba Center brought, for the sign-in screen to say once after an update
 * (2026-12-09, the owner: "after update complete then show the login with update things update
 * changes").
 *
 * Kept here, in the app, rather than asked of the website: the update usually installs while the
 * app is closed, and the first start of the new version has nobody signed in to ask with. So a
 * version carries its own notes. Plain words, one line each, written for the person who sells —
 * add the next version's lines before it is tagged.
 */

export const RELEASE_NOTES: Readonly<Record<string, readonly string[]>> = {
  "0.2.4": [
    "Selling to BOT - STAR runs by itself: the app sends the login code the bot asks for, signs out and presses its confirm button.",
    "The Telegram and proxy accounts you connected on center.sabamobela.com come to this PC by themselves after you sign in: no code to type again.",
    "A newly connected Telegram account reads all its buyers' history: a short wait Telegram asks for is waited out, not the end of the read.",
    "Every account file you import is kept in the database too, earlier imports included.",
    "The sign-in screen shows both ways in at once: Sign in with Saba MoBeLa, or your email and password.",
    "A downloaded update is offered as soon as you open the app, and the first start after it tells you what changed.",
    "Your data moved to its own folder in your Windows profile, and stays put through every update.",
    "A cloud password held on an account is removed as soon as it can be.",
    "Inventory: filter by any column from its header; Live run shows every account's step as it happens.",
    "Delivery keys say whose accounts they send: your own team's, or a client's.",
  ],
};

type Rank = readonly [number, number, number];

function rank(version: string): Rank | null {
  const found = /^(\d+)\.(\d+)\.(\d+)/.exec(version.trim());
  return found ? [Number(found[1]), Number(found[2]), Number(found[3])] : null;
}

function compare(a: Rank, b: Rank): number {
  for (let i = 0; i < 3; i += 1) {
    if (a[i] !== b[i]) return a[i] - b[i];
  }
  return 0;
}

export type WhatsNew = {
  /** *Updated to 0.2.4*, or *Updated from 0.2.3 to 0.2.4*. */
  title: string;
  /** Every line of every version after `previous`, up to and including `version`, newest first.
   *  Empty when none was written: the title alone is said then. */
  items: string[];
};

/** What to say on the first start of `version`, updated from `previous` (null when not known). */
export function whatsNew(version: string, previous: string | null | undefined): WhatsNew {
  const to = rank(version);
  const from = previous ? rank(previous) : null;
  const title = previous ? `Updated from ${previous} to ${version}` : `Updated to ${version}`;
  if (!to) return { title, items: [] };
  const versions = Object.keys(RELEASE_NOTES)
    .map((key) => ({ key, at: rank(key) }))
    .filter((entry): entry is { key: string; at: Rank } => entry.at !== null)
    .filter(({ at }) => compare(at, to) <= 0 && (from === null ? compare(at, to) === 0 : compare(at, from) > 0))
    .sort((a, b) => compare(b.at, a.at));
  return { title, items: versions.flatMap(({ key }) => [...RELEASE_NOTES[key]]) };
}
