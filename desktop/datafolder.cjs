/*
 * Where the installed app keeps its data, and the move from the name it had (2026-11-29).
 *
 * The folder was `%LOCALAPPDATA%\TG Sell Automations`, the app's name until the operator renamed
 * it Saba Center (`components/brand.tsx`). The owner, 2026-11-29: *"rename this also, make
 * %LOCALAPPDATA%\Saba center, keep this"*. It is `%LOCALAPPDATA%\Saba Center` now.
 *
 * That folder is everything a PC has: the database, the vault with the Telegram accounts' session
 * files, the backups kept there, the logs, and the browser data with the kept sign-in
 * (`main.cjs` makes it Electron's `userData`). A new name with nothing in it would open as a PC
 * that had never been set up, with every account apparently gone. So a folder under the old
 * name is **moved**, whole, the first time a copy that knows the new name starts: one rename by
 * the file system, on one volume, before anything opens a file in it.
 *
 * The rules, which `datafolder.test.cjs` holds with real folders:
 *
 *  - Only the old name is there: it is renamed. Refused (a file in it still open, a scanner
 *    walking it), the app opens the data **where it is** and tries again at its next start.
 *    Never a second, empty folder begun beside the data.
 *  - Both are there: the one that holds the database is the app's. The new name wins when it
 *    does, or when neither does; an empty folder under the new name gives way to the old one.
 *    Nothing is ever deleted but that empty folder.
 *  - Neither is there: the new name, made by the start as it always was.
 *
 * What the keyring files the vault's pepper under (`tg-sell-automations`) is not this folder's
 * name and does not change: a pepper filed under a new name would be a vault nobody can open.
 *
 * No Electron in here, so `node --test` can hold it.
 */
const fs = require("node:fs");
const path = require("node:path");

const NAME = "Saba Center";
const NAME_BEFORE = "TG Sell Automations";
/** The database, which is what makes a folder the one in use. */
const DATABASE = path.join("data", "app.db");
/** The window's own log, beside the server's (`startup.cjs` writes how a start ended there). */
const NOTES = "desktop.log";

function isThere(folder) {
  try {
    return fs.statSync(folder).isDirectory();
  } catch {
    return false;
  }
}

function holdsADatabase(folder) {
  return fs.existsSync(path.join(folder, DATABASE));
}

function isEmpty(folder) {
  try {
    return fs.readdirSync(folder).length === 0;
  } catch {
    return false;
  }
}

/**
 * The data folder under `local` (`%LOCALAPPDATA%`), moved from its old name when it has to be.
 *
 * Returns `{ folder, moved, said }`: the folder to open, whether this call moved it there, and
 * a sentence for the log when something is worth saying, else null. Never throws: whatever
 * goes wrong, the app is given the folder its data is in.
 */
function dataFolder(local, { rename = fs.renameSync } = {}) {
  const now = path.join(local, NAME);
  const before = path.join(local, NAME_BEFORE);
  const said = (folder, moved, sentence) => ({ folder, moved, said: sentence });

  const move = () => {
    try {
      rename(before, now);
      return said(now, true, `moved from ${before} to ${now}`);
    } catch (error) {
      // Another start of the app moved it between the look and the rename.
      if (isThere(now) && !isThere(before)) return said(now, false, null);
      const why = error && error.code ? `${error.code}: ${error.message}` : String(error);
      return said(
        before,
        false,
        `still ${before}: it could not be moved to ${now} (${why}); tried again at the next start`,
      );
    }
  };

  if (!isThere(before)) return said(now, false, null);
  if (!isThere(now)) return move();

  if (holdsADatabase(now)) {
    return said(now, false, `${now} holds the database; ${before} is there too and is left as it is`);
  }
  if (isEmpty(now)) {
    try {
      fs.rmdirSync(now);
    } catch {
      // Not empty after all, or not ours to remove: the data is opened where it is.
      return said(before, false, `still ${before}: an empty ${now} could not be removed`);
    }
    return move();
  }
  if (holdsADatabase(before)) {
    return said(
      before,
      false,
      `still ${before}: it holds the database, and ${now} is there with other files and none`,
    );
  }
  return said(now, false, null);
}

/**
 * Add `sentence` to the window's log in `folder`, and return the file; null when there is
 * nothing to say or it could not be written, which changes nothing about the start.
 */
function writeNote(folder, sentence, { now = () => new Date() } = {}) {
  if (!sentence) return null;
  const file = path.join(folder, "data", "logs", NOTES);
  try {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.appendFileSync(file, `${now().toISOString()} data folder: ${sentence}\n`, "utf8");
    return file;
  } catch {
    return null;
  }
}

module.exports = { DATABASE, NAME, NAME_BEFORE, NOTES, dataFolder, writeNote };
