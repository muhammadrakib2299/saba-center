/*
 * What a page of the window may open, where it may go and what it may use (D240), as rules of
 * their own. `main.cjs` gives them the app's address, `http://127.0.0.1:<port>`, and wires them
 * to Electron; nothing is the app's before that port is known.
 *
 * Until 2026-11-25 (install review, second pass) the rules were written inside `main.cjs`, and a
 * test held only their lines: a rewrite that kept those lines and let in another address would
 * have passed it. They are run on addresses and permissions now, those that must be refused
 * among them (`guard.test.cjs`).
 *
 * No Electron in here, so `node --test` can hold it.
 */

/** Whether `target` is at the app's own address, `origin`. Not before the port is known (a null
 *  `origin`), and never something that is not an address. */
function isTheApps(origin, target) {
  if (origin === null) return false;
  try {
    return new URL(target).origin === origin;
  } catch {
    return false;
  }
}

/** Whether an address may be handed to the person's own browser: http or https only, so a link
 *  can never start a program or open a file through this app. */
function mayGoToTheBrowser(url) {
  try {
    const { protocol } = new URL(url);
    return protocol === "https:" || protocol === "http:";
  } catch {
    // Not an address at all: nothing is opened.
    return false;
  }
}

/*
 * What a page may use (2026-11-25, install review, installer A12). Electron says yes to every
 * permission a page asks for unless it is told otherwise: the camera and the microphone, the
 * PC's location, notifications. The app's pages use one, to write to the clipboard, which every
 * copy button does (`navigator.clipboard.writeText`, the recovery key's among them). That is all
 * they are given, and only at the app's own address. A page mostly looks a permission up before
 * it asks, and goes ahead without asking when the answer is yes, so the look (a check) and the
 * asking (a request) are answered alike.
 */
function whatAPageMayUse(origin, permission, address) {
  return permission === "clipboard-sanitized-write" && isTheApps(origin, address);
}

module.exports = {
  isTheApps,
  mayGoToTheBrowser,
  whatAPageMayUse,
};
