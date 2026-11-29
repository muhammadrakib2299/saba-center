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
 *    walking it), it is tried again a few times over a few seconds, looking afresh each time;
 *    still refused, the app opens the data **where it is** and tries again at its next start.
 *    Never a second, empty folder begun beside the data.
 *  - Both are there: the one that holds the database is the app's. The new name wins when it
 *    does, or when neither does; an empty folder under the new name gives way to the old one.
 *    Nothing is ever deleted but that empty folder. When **both** hold a database the answer
 *    says so (`bothHoldData`), and the window tells the person once, naming both.
 *  - Neither is there: the new name, made by the start as it always was.
 *  - Never the folder the program itself is installed in (D253), which the new name can be:
 *    the data stays under the old name, or is begun there. See `look`.
 *
 * Why it tries again (D253). *Restart to update* runs the new installer out of the old folder
 * itself (`<data>\updates\Saba-Center-Setup-<version>.exe`, `update.cjs`), and the installer
 * opens the new version while it is still ending: for a moment Windows will not rename a folder
 * a running program was started from. That first start is the one that matters most, so it
 * waits for the moment to pass, about three seconds at the longest. The same looking-afresh
 * settles two starts at once, where one finds the other has moved the folder already. The wait
 * holds the thread: `main.cjs` needs the folder before it asks Electron for the single-instance
 * lock, which is keyed on it.
 *
 * A move leaves a few lines in the new folder, `moved-from.txt`: where the data was, when, and
 * which version moved it, for a person who finds the old name gone. And `both-folders-said.txt`
 * is where the window writes that it has told the person about a second folder with a database
 * (`bothFoldersNotice`), so that it tells them once.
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
/** Left in the folder a move made, for a person: where the data was (`writeMovedFrom`). */
const MOVED_FROM = "moved-from.txt";
/** In the folder in use: the left-alone folders the person has been told about. */
const BOTH_SAID = "both-folders-said.txt";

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

/** How many times a refused move is tried in one start, and the wait between two: about 3 s. */
const ATTEMPTS = 5;
const PAUSE_MS = 750;

/** How a thread waits where it may: asleep, on a lock nobody else holds, until the time is up. */
function asleep(milliseconds) {
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, milliseconds);
}

/**
 * Wait, without giving the turn away: nothing else may run before the folder is known.
 * Where a thread may not wait asleep (a runtime can refuse its main thread that), the clock is
 * watched instead, which takes as long and is only less quiet.
 */
function waitFor(milliseconds, { sleep = asleep } = {}) {
  try {
    sleep(milliseconds);
  } catch {
    const until = Date.now() + milliseconds;
    while (Date.now() < until);
  }
}

/** This copy's version, from the package the window is part of; null when it cannot be read. */
function ownVersion() {
  try {
    return String(require("./package.json").version || "") || null;
  } catch {
    return null;
  }
}

/**
 * Say, in the folder the data was moved to, where it was: for a person, and read by nothing.
 * A folder moved twice keeps both. Not written, it changes nothing about the start.
 */
function writeMovedFrom(folder, before, { now = () => new Date(), version = null } = {}) {
  const file = path.join(folder, MOVED_FROM);
  const lines = [
    "Saba Center's data folder was moved here, whole, when the app started.",
    `From: ${before}`,
    `To:   ${folder}`,
    `When: ${now().toISOString()}`,
    `By:   Saba Center ${version || "(version not known)"}`,
    "",
    "",
  ];
  try {
    fs.appendFileSync(file, lines.join("\r\n"), "utf8");
    return file;
  } catch {
    return null;
  }
}

/** The folder the program itself is in: where the installer put it (`Saba Center.exe`'s own). */
function programFolder() {
  return path.dirname(process.execPath);
}

/** Whether two paths are one folder, as the system spells folders: on Windows, without regard
 *  to case. */
function isTheSameFolder(one, other) {
  return Boolean(one) && path.relative(one, other) === "";
}

/**
 * One look at the two folders, and what it comes to. As `dataFolder` answers, with `refused`
 * when a move was tried and Windows would not make it, which is the one answer worth another
 * look a moment later.
 */
function look(local, rename, program) {
  const now = path.join(local, NAME);
  const before = path.join(local, NAME_BEFORE);
  const said = (folder, moved, sentence) => ({ folder, moved, said: sentence });

  // The folder the program is installed in is never begun as its data folder (D253). The
  // installer lets that folder be chosen, and puts the program in a folder of the product's
  // name inside the one chosen: chosen as %LOCALAPPDATA%, that is this very folder, since
  // 0.2.4 gave the data folder the same name. An update and an uninstall both empty the
  // program's folder, whole (electron-builder's `RMDir /r $INSTDIR`): data begun among the
  // program's files would go with the next update. So for such a copy the data stays under,
  // or is begun under, the name it had before, as it was for it until 0.2.4. Unless a
  // database is in there already: then that is the data, whatever put it there, and the
  // installer and the uninstaller both refuse to empty the folder (`build/installer.nsh`).
  if (isTheSameFolder(program, now) && !holdsADatabase(now)) {
    return said(
      before,
      false,
      `still ${before}: ${now} is the folder the program itself is installed in, which an update empties`,
    );
  }

  const move = () => {
    try {
      rename(before, now);
      return said(now, true, `moved from ${before} to ${now}`);
    } catch (error) {
      // Another start of the app moved it between the look and the rename.
      if (isThere(now) && !isThere(before)) return said(now, false, null);
      const why = error && error.code ? `${error.code}: ${error.message}` : String(error);
      return {
        ...said(
          before,
          false,
          `still ${before}: it could not be moved to ${now} (${why}); tried again at the next start`,
        ),
        refused: true,
      };
    }
  };

  if (!isThere(before)) return said(now, false, null);
  if (!isThere(now)) return move();

  if (holdsADatabase(now)) {
    const found = said(
      now,
      false,
      `${now} holds the database; ${before} is there too and is left as it is`,
    );
    // Two databases: the app cannot know which the person means, and must not guess silently.
    if (holdsADatabase(before)) found.bothHoldData = { inUse: now, leftAsItIs: before };
    return found;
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
 * The data folder under `local` (`%LOCALAPPDATA%`), moved from its old name when it has to be.
 *
 * Returns `{ folder, moved, said }`: the folder to open, whether this call moved it there, and
 * a sentence for the log when something is worth saying, else null. And `bothHoldData`,
 * `{ inUse, leftAsItIs }`, only when each folder holds a database of its own. Never throws:
 * whatever goes wrong, the app is given the folder its data is in.
 *
 * A refused move is looked at again, `attempts` times in all with `wait(pauseMs)` between two.
 * The wait does not return to the event loop: `main.cjs` needs the folder before Electron
 * takes its single-instance lock, which is keyed on it.
 *
 * `program` is the folder the program itself is in, which is never begun as the data folder.
 */
function dataFolder(
  local,
  {
    rename = fs.renameSync,
    wait = waitFor,
    attempts = ATTEMPTS,
    pauseMs = PAUSE_MS,
    now = () => new Date(),
    version = ownVersion(),
    program = programFolder(),
  } = {},
) {
  let found = look(local, rename, program);
  let tries = 1;
  while (found.refused && tries < attempts) {
    wait(pauseMs);
    found = look(local, rename, program);
    tries += 1;
  }
  const { refused, ...answer } = found;
  if (tries > 1) {
    // Worth knowing on a real PC: whether the wait is what let the move through.
    if (refused) answer.said = `${answer.said} (${tries} tries at this one)`;
    else if (answer.moved) answer.said = `${answer.said} (at try ${tries}; Windows refused it until then)`;
  }
  if (answer.moved) {
    writeMovedFrom(answer.folder, path.join(local, NAME_BEFORE), { now, version });
  }
  return answer;
}

/** Whether the person was told already that `leftAsItIs` holds data too (`BOTH_SAID`, in the
 *  folder in use): one line for each folder said, the time and then its path, which Windows
 *  spells without regard to case. */
function bothWasSaid({ inUse, leftAsItIs }) {
  try {
    const wanted = leftAsItIs.toLowerCase();
    return fs
      .readFileSync(path.join(inUse, BOTH_SAID), "utf8")
      .split(/\r?\n/)
      .some((line) => line.slice(line.indexOf(" ") + 1).toLowerCase() === wanted);
  } catch {
    return false;
  }
}

/**
 * What to tell the person when both folders hold a database, or null: when they do not, or
 * when this was said before about the same left-alone folder.
 *
 * The new name wins, as it always did, and until D253 that was said only in `desktop.log`,
 * which nobody opens: a PC put back on an older version, or a second copy still on one, begins
 * a database under the old name, and the person saw two sets of data with nothing to say so.
 *
 * `{ box, remember }`: the message box's options, and what to call once it has been shown, so
 * that it is said one time and not at every start. Shown by `main.cjs` once its window is on
 * screen; nothing about the start waits for it.
 */
function bothFoldersNotice(found, { now = () => new Date() } = {}) {
  const both = found && found.bothHoldData;
  if (!both || bothWasSaid(both)) return null;
  return {
    box: {
      type: "warning",
      buttons: ["OK"],
      defaultId: 0,
      cancelId: 0,
      noLink: true,
      title: "Saba Center",
      message: "Two folders on this PC hold Saba Center data.",
      detail:
        `Saba Center is using this one:\n${both.inUse}\n\n` +
        "This one holds a database too. It is not used, and was left exactly as it is:\n" +
        `${both.leftAsItIs}\n\n` +
        "Nothing was deleted and nothing was merged. If accounts you expect are missing, they " +
        "may be in the second folder: close Saba Center and ask support before changing " +
        "either one.\n\n" +
        "This is shown once. Both folders are also named in the log, data\\logs\\desktop.log, " +
        "in the first one.",
    },
    remember() {
      try {
        fs.appendFileSync(
          path.join(both.inUse, BOTH_SAID),
          `${now().toISOString()} ${both.leftAsItIs}\n`,
          "utf8",
        );
        return true;
      } catch {
        // Not written, it is said again at the next start, which harms nothing.
        return false;
      }
    },
  };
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

module.exports = {
  ATTEMPTS,
  BOTH_SAID,
  DATABASE,
  MOVED_FROM,
  NAME,
  NAME_BEFORE,
  NOTES,
  PAUSE_MS,
  bothFoldersNotice,
  dataFolder,
  waitFor,
  writeMovedFrom,
  writeNote,
};
