/**
 * Where a browser goes once it is in, when it was sent to sign in on its way to a page of the
 * server's own (2026-11-25, install review, second pass).
 *
 * On a PC, Help's *API reference* opens center.sabamobela.com's in the person's own browser
 * (D240). A browser that had not signed in to center was answered with a bare 401 in JSON,
 * *The vault is locked*. Center sends such a browser to its front page now, as
 * `/?then=api-reference` (`main.py`, `REFERENCE_AFTER_SIGN_IN`), and the gate takes it on to the
 * reference once the person is in. The way through the sign-in may leave this site and come back
 * (the hand-off, D128), and the address it comes back to says nothing of it, so the wish is kept
 * for the tab, in the browser's session storage, until it is used.
 *
 * A closed list: where the browser is taken is one of this app's own addresses, never one a link
 * wrote.
 */

/** The address's word for it, and the name it is kept under for the tab. */
export const THEN = "then";
export const THEN_KEPT = "saba-center.then";

/** The pages a browser may be taken on to, by the name the server sends. */
const PAGES: Readonly<Record<string, string>> = { "api-reference": "/api/docs" };

type Kept = Pick<Storage, "getItem" | "setItem" | "removeItem">;

/** The page an address asks to be taken on to, or null. */
export function pageAsked(search: string): string | null {
  const asked = new URLSearchParams(search).get(THEN);
  return asked !== null && Object.hasOwn(PAGES, asked) ? PAGES[asked] : null;
}

/** Keep the page an address asks for, for this tab. An address that asks for none changes
 *  nothing: the one the gate comes back to after a hand-off is `/` alone. */
export function keepPageAsked(search: string, storage: () => Kept): void {
  const page = pageAsked(search);
  if (page === null) return;
  try {
    storage().setItem(THEN_KEPT, page);
  } catch {
    // Nowhere to keep it: the person lands on the dashboard, signed in, as before.
  }
}

/** The page to go on to now: the one kept for this tab once the person is in the app, taken
 *  out; until then null, and what is kept stays. The gate asks on every change of whether the
 *  person is in. Taken while still signed out, the page was gone to at once, center answered
 *  it with the sign-in again, `/?then=api-reference`, which kept it again: a loop the browser
 *  never left. */
export function pageToGoOnTo(inTheApp: boolean, storage: () => Kept): string | null {
  return inTheApp ? takePageKept(storage) : null;
}

/** The page kept for this tab, taken out so that it is gone to once, or null. Only a page of
 *  the list is given back, whatever the storage holds. */
export function takePageKept(storage: () => Kept): string | null {
  try {
    const kept = storage().getItem(THEN_KEPT);
    if (kept === null) return null;
    storage().removeItem(THEN_KEPT);
    return Object.values(PAGES).includes(kept) ? kept : null;
  } catch {
    return null;
  }
}
