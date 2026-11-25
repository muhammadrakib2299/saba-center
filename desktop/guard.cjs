/*
 * What a page of the window may open, where it may go and what it may use (D240), as rules of
 * their own. `main.cjs` gives them the app's address, `http://127.0.0.1:<port>`, and wires them
 * to Electron; nothing is the app's before that port is known.
 *
 * Until 2026-11-25 (install review, second pass) the rules were written inside `main.cjs`, and a
 * test held only their lines: a rewrite that kept those lines and let in another address would
 * have passed it. They are run on addresses and permissions now, those that must be refused
 * among them (`guard.test.cjs`). And the switches that would let a debugger in from outside are
 * taken off the installed app's command line here.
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

/*
 * No debugger from outside (2026-11-25, install review, second pass). `devTools: false` keeps
 * the developer tools from being opened on the installed app's pages, and its fuses refuse
 * Node's `--inspect` and `NODE_OPTIONS` (`scripts/after-pack.cjs`). Neither closes Chromium's
 * own door: started as `Saba Center.exe --remote-debugging-port=9222`, or with
 * `--remote-debugging-pipe`, the program let anything on the PC attach to the page that holds
 * the signed-in session and read its cookies, and no fuse covers those switches. Electron reads
 * them only once the app's own script has run, when it starts its message loop (which is how a
 * switch that script appends takes effect), so the installed app takes them off its command line
 * before that. Run from its source (`npm start`) they are left alone.
 */
const DEBUGGER_SWITCHES = Object.freeze(["remote-debugging-port", "remote-debugging-pipe"]);

/** Take the debugger's switches off `commandLine` (Electron's `app.commandLine`) in the
 *  installed app. Returns the ones it took off. */
function closeTheDebuggersDoor(commandLine, { packaged }) {
  if (!packaged) return [];
  const given = DEBUGGER_SWITCHES.filter((name) => commandLine.hasSwitch(name));
  for (const name of given) commandLine.removeSwitch(name);
  return given;
}

module.exports = {
  DEBUGGER_SWITCHES,
  closeTheDebuggersDoor,
  isTheApps,
  mayGoToTheBrowser,
  whatAPageMayUse,
};
