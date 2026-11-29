/*
 * The app's data folder is `%LOCALAPPDATA%\Saba Center`, and a folder under the name before it
 * is moved there the first time the app starts (`datafolder.cjs`).
 *
 *   node --test desktop/
 *
 * Run by `scripts/build_installer.py` before anything is wrapped. Real folders in the system's
 * temporary one: the move is the file system's own rename, and what matters is what it leaves.
 * A refusal is a rename that throws as Windows' does, and the wait between two tries is the
 * test's own, so nothing here waits (D253).
 */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const {
  ATTEMPTS,
  BOTH_SAID,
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
} = require("./datafolder.cjs");

/** A `%LOCALAPPDATA%` of its own for one test. */
function aLocal() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "saba-center-datafolder-"));
}

/** A data folder as the app leaves one: its database, a session file in the vault, the port. */
function inUse(folder, { database = true } = {}) {
  fs.mkdirSync(path.join(folder, "data", "vault", "15550001111"), { recursive: true });
  if (database) fs.writeFileSync(path.join(folder, "data", "app.db"), "the database");
  fs.writeFileSync(path.join(folder, "data", "vault", "15550001111", "credential.enc"), "sealed");
  fs.writeFileSync(path.join(folder, "desktop-port"), "18765");
  return folder;
}

function holds(folder) {
  return (
    fs.readFileSync(path.join(folder, "data", "app.db"), "utf8") === "the database" &&
    fs.readFileSync(path.join(folder, "data", "vault", "15550001111", "credential.enc"), "utf8") === "sealed" &&
    fs.readFileSync(path.join(folder, "desktop-port"), "utf8") === "18765"
  );
}

/** Windows refusing the rename: a file in the folder is open, or a program runs from it. */
function refusal() {
  return Object.assign(new Error("EBUSY: resource busy or locked, rename"), { code: "EBUSY" });
}

/** A wait that takes no time and remembers what it was asked for. */
function countedWaits() {
  const waits = [];
  return { waits, wait: (milliseconds) => waits.push(milliseconds) };
}

test("the folder is the app's own name", () => {
  assert.equal(NAME, "Saba Center");
  assert.equal(NAME_BEFORE, "TG Sell Automations");
});

test("a PC the app never ran on gets the new name, and nothing is made yet", () => {
  const local = aLocal();

  const found = dataFolder(local);

  assert.deepEqual(found, { folder: path.join(local, NAME), moved: false, said: null });
  assert.deepEqual(fs.readdirSync(local), [], "the start makes the folder, as it always did");
});

test("a folder under the old name is moved, whole, the first time", () => {
  const local = aLocal();
  inUse(path.join(local, NAME_BEFORE));

  const found = dataFolder(local);

  assert.equal(found.folder, path.join(local, NAME));
  assert.equal(found.moved, true);
  assert.match(found.said, /moved/);
  assert.ok(holds(found.folder), "the database, the vault and the port went with it");
  assert.deepEqual(fs.readdirSync(local), [NAME], "nothing is left under the old name");
});

test("a folder already under the new name is used as it is", () => {
  const local = aLocal();
  inUse(path.join(local, NAME));

  assert.deepEqual(dataFolder(local), { folder: path.join(local, NAME), moved: false, said: null });
  assert.ok(holds(path.join(local, NAME)));
});

test("the next start after a move finds it where it was put", () => {
  const local = aLocal();
  inUse(path.join(local, NAME_BEFORE));
  dataFolder(local);

  assert.deepEqual(dataFolder(local), { folder: path.join(local, NAME), moved: false, said: null });
});

test("a move Windows refuses leaves the app on its data, and is tried again at the next start", () => {
  const local = aLocal();
  const before = inUse(path.join(local, NAME_BEFORE));
  const { waits, wait } = countedWaits();
  let asked = 0;
  const refused = () => {
    asked += 1;
    throw refusal();
  };

  const found = dataFolder(local, { rename: refused, wait });

  assert.deepEqual(Object.keys(found), ["folder", "moved", "said"]);
  assert.equal(found.folder, before, "the app opens the data it has");
  assert.equal(found.moved, false);
  assert.match(found.said, /EBUSY/);
  assert.match(found.said, /next start/);
  assert.match(found.said, new RegExp(`\\(${ATTEMPTS} tries at this one\\)$`));
  assert.equal(asked, ATTEMPTS, "tried a few times in this start, and then no more");
  assert.deepEqual(waits, Array(ATTEMPTS - 1).fill(PAUSE_MS), "with a wait between two tries");
  assert.ok(holds(before));
  assert.equal(fs.existsSync(path.join(local, NAME)), false, "no second, empty folder is begun");
  assert.equal(fs.existsSync(path.join(before, MOVED_FROM)), false, "nothing moved, nothing said");

  assert.equal(dataFolder(local).folder, path.join(local, NAME), "the next start moves it");
});

// ------------------------------------------------ a refusal is tried again in the same start

test("the tries in one start take about three seconds, and no longer", () => {
  assert.equal(ATTEMPTS, 5);
  const waited = (ATTEMPTS - 1) * PAUSE_MS;
  assert.ok(waited >= 2500 && waited <= 3500, `${waited} ms`);
});

test("a move refused while the installer is still ending goes through a moment later", () => {
  // *Restart to update* runs the installer out of the old folder itself, and it opens the new
  // version while it is still there: the first rename is refused, and so is the second.
  const local = aLocal();
  inUse(path.join(local, NAME_BEFORE));
  const { waits, wait } = countedWaits();
  let asked = 0;
  const refusedTwice = (from, to) => {
    asked += 1;
    if (asked <= 2) throw refusal();
    fs.renameSync(from, to);
  };

  const found = dataFolder(local, { rename: refusedTwice, wait });

  assert.equal(found.folder, path.join(local, NAME));
  assert.equal(found.moved, true);
  assert.match(found.said, /^moved from .* \(at try 3; Windows refused it until then\)$/);
  assert.deepEqual(waits, [PAUSE_MS, PAUSE_MS], "it waited twice, and not once it had moved");
  assert.ok(holds(found.folder));
  assert.deepEqual(fs.readdirSync(local), [NAME], "nothing is left under the old name");
});

test("a move that goes through at once waits for nothing", () => {
  const local = aLocal();
  inUse(path.join(local, NAME_BEFORE));
  const { waits, wait } = countedWaits();

  const found = dataFolder(local, { wait });

  assert.equal(found.said, `moved from ${path.join(local, NAME_BEFORE)} to ${path.join(local, NAME)}`);
  assert.deepEqual(waits, []);
});

test("two starts, the first refused: it finds what the second moved while it waited", () => {
  // The window finds its folder before Electron's single-instance lock, which is keyed on it.
  // A start that fell back to the old name while another took the new one would not be joined
  // to it, and would begin an empty folder beside the data. Looking again, it opens the same.
  const local = aLocal();
  const before = inUse(path.join(local, NAME_BEFORE));
  let asked = 0;
  const refused = () => {
    asked += 1;
    throw refusal();
  };
  const theOtherStartMovesIt = () => fs.renameSync(before, path.join(local, NAME));

  const found = dataFolder(local, { rename: refused, wait: theOtherStartMovesIt });

  assert.deepEqual(found, { folder: path.join(local, NAME), moved: false, said: null });
  assert.equal(asked, 1, "it does not try to move what is no longer there");
  assert.ok(holds(found.folder));
  assert.equal(fs.existsSync(before), false, "and nothing is begun under the old name");
  assert.equal(fs.existsSync(path.join(found.folder, MOVED_FROM)), false, "the other start says it moved it");
});

test("each try looks at both folders afresh: a new folder that appears meanwhile is not moved over", () => {
  // While this start waited, something made the new folder and put a database in it.
  const local = aLocal();
  const before = inUse(path.join(local, NAME_BEFORE));
  let asked = 0;
  const refused = () => {
    asked += 1;
    throw refusal();
  };
  const aDatabaseAppears = () => {
    fs.mkdirSync(path.join(local, NAME, "data"), { recursive: true });
    fs.writeFileSync(path.join(local, NAME, "data", "app.db"), "another database");
  };

  const found = dataFolder(local, { rename: refused, wait: aDatabaseAppears });

  assert.equal(asked, 1);
  assert.equal(found.folder, path.join(local, NAME), "the new name wins when it holds a database");
  assert.equal(found.moved, false);
  assert.deepEqual(found.bothHoldData, { inUse: path.join(local, NAME), leftAsItIs: before });
  assert.ok(holds(before), "the old one is left as it is");
});

test("the wait holds the thread: nothing else runs before the folder is known", async () => {
  let ran = false;
  setImmediate(() => {
    ran = true;
  });
  const started = Date.now();

  waitFor(60);

  assert.equal(ran, false, "the turn was not given away");
  assert.ok(Date.now() - started >= 50, `waited ${Date.now() - started} ms`);
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(ran, true);
});

test("where a thread may not wait asleep, the wait still takes its time", () => {
  const started = Date.now();
  const refusedToSleep = () => {
    throw new TypeError("Atomics.wait cannot be called in this context");
  };

  waitFor(60, { sleep: refusedToSleep });

  assert.ok(Date.now() - started >= 50, `waited ${Date.now() - started} ms`);
});

// --------------------------------------------------------- a move says where the data was

test("a move leaves a note in the new folder: where the data was, when, and which version", () => {
  const local = aLocal();
  const before = inUse(path.join(local, NAME_BEFORE));

  const found = dataFolder(local, { now: () => new Date("2026-11-30T03:04:05Z"), version: "0.2.4" });

  const note = fs.readFileSync(path.join(found.folder, MOVED_FROM), "utf8");
  assert.deepEqual(note.split("\r\n"), [
    "Saba Center's data folder was moved here, whole, when the app started.",
    `From: ${before}`,
    `To:   ${path.join(local, NAME)}`,
    "When: 2026-11-30T03:04:05.000Z",
    "By:   Saba Center 0.2.4",
    "",
    "",
  ]);
  assert.ok(holds(found.folder), "beside the data, which is as it was");
});

test("the note names this copy's own version when it is not given one", () => {
  const local = aLocal();
  inUse(path.join(local, NAME_BEFORE));

  const found = dataFolder(local);

  const { version } = require("./package.json");
  assert.match(version, /^\d+\.\d+\.\d+/);
  assert.ok(fs.readFileSync(path.join(found.folder, MOVED_FROM), "utf8").includes(`By:   Saba Center ${version}\r\n`));
});

test("no move, no note: a new PC, and a folder already under the new name", () => {
  const fresh = aLocal();
  dataFolder(fresh);
  assert.deepEqual(fs.readdirSync(fresh), []);

  const already = aLocal();
  inUse(path.join(already, NAME));
  dataFolder(already);
  assert.equal(fs.existsSync(path.join(already, NAME, MOVED_FROM)), false);
});

test("a folder moved twice keeps both notes, and a note that cannot be written stops nothing", () => {
  const local = aLocal();
  const folder = inUse(path.join(local, NAME));
  writeMovedFrom(folder, "C:\\one", { now: () => new Date("2026-11-30T00:00:00Z"), version: "0.2.4" });
  const file = writeMovedFrom(folder, "C:\\two", { now: () => new Date("2026-12-01T00:00:00Z") });

  assert.equal(file, path.join(folder, MOVED_FROM));
  const note = fs.readFileSync(file, "utf8");
  assert.ok(note.includes("From: C:\\one\r\n") && note.includes("From: C:\\two\r\n"));
  assert.ok(note.includes("By:   Saba Center (version not known)\r\n"));

  // Something of that name is in the way, a folder: the data is moved all the same.
  const other = aLocal();
  const before = inUse(path.join(other, NAME_BEFORE));
  fs.mkdirSync(path.join(before, MOVED_FROM));
  const found = dataFolder(other);
  assert.equal(found.moved, true);
  assert.ok(holds(found.folder));
});

test("two starts at once: the one that lost the move opens what the other moved", () => {
  const local = aLocal();
  inUse(path.join(local, NAME_BEFORE));
  // The other start's move lands between this one's look and its own rename.
  const lost = (from, to) => {
    fs.renameSync(from, to);
    throw Object.assign(new Error("ENOENT: no such file or directory"), { code: "ENOENT" });
  };

  const found = dataFolder(local, { rename: lost });

  assert.equal(found.folder, path.join(local, NAME));
  assert.ok(holds(found.folder));
});

test("both there, and the new one holds a database: it is the app's, and the old is left alone", () => {
  const local = aLocal();
  inUse(path.join(local, NAME));
  const before = inUse(path.join(local, NAME_BEFORE));
  const { waits, wait } = countedWaits();

  const found = dataFolder(local, { wait });

  assert.equal(found.folder, path.join(local, NAME));
  assert.equal(found.moved, false);
  assert.match(found.said, /left as it is/);
  assert.ok(holds(before), "never deleted: a person may have put it back there");
  // Each holds a database of its own: the answer says so, for the window to tell the person.
  assert.deepEqual(found.bothHoldData, { inUse: path.join(local, NAME), leftAsItIs: before });
  assert.deepEqual(waits, [], "nothing was refused, so nothing is tried again");
});

test("both there, and only the new one holds a database: nothing to tell anybody", () => {
  const local = aLocal();
  inUse(path.join(local, NAME));
  // A backup folder left under the old name, say: files, and no database.
  inUse(path.join(local, NAME_BEFORE), { database: false });

  const found = dataFolder(local);

  assert.equal(found.folder, path.join(local, NAME));
  assert.equal("bothHoldData" in found, false);
  assert.equal(bothFoldersNotice(found), null);
});

test("both there, and the new one is empty: the old one takes its place", () => {
  const local = aLocal();
  inUse(path.join(local, NAME_BEFORE));
  fs.mkdirSync(path.join(local, NAME));

  const found = dataFolder(local);

  assert.equal(found.folder, path.join(local, NAME));
  assert.equal(found.moved, true);
  assert.ok(holds(found.folder));
  assert.deepEqual(fs.readdirSync(local), [NAME]);
});

test("both there, and only the old one holds a database: the data wins over the name", () => {
  const local = aLocal();
  const before = inUse(path.join(local, NAME_BEFORE));
  // Something made the new folder and put a file in it, and no database.
  fs.mkdirSync(path.join(local, NAME, "data", "logs"), { recursive: true });
  fs.writeFileSync(path.join(local, NAME, "data", "logs", "desktop.log"), "a line");

  const found = dataFolder(local);

  assert.equal(found.folder, before);
  assert.equal(found.moved, false);
  assert.match(found.said, /holds the database/);
  assert.ok(fs.existsSync(path.join(local, NAME, "data", "logs", "desktop.log")), "nothing is deleted");
  assert.equal("bothHoldData" in found, false, "one database, so nothing to choose between");
});

test("both there and neither holds a database: the new name", () => {
  const local = aLocal();
  inUse(path.join(local, NAME_BEFORE), { database: false });
  inUse(path.join(local, NAME), { database: false });

  assert.equal(dataFolder(local).folder, path.join(local, NAME));
});

test("what happened is written in the window's log, in the folder that is used", () => {
  const local = aLocal();
  inUse(path.join(local, NAME_BEFORE));
  const found = dataFolder(local);

  const file = writeNote(found.folder, found.said, { now: () => new Date("2026-11-29T06:00:00Z") });

  assert.equal(file, path.join(found.folder, "data", "logs", NOTES));
  assert.match(fs.readFileSync(file, "utf8"), /^2026-11-29T06:00:00\.000Z data folder: .*moved/);
});

test("nothing to say writes nothing, and a log that cannot be written stops nothing", () => {
  const local = aLocal();

  assert.equal(writeNote(path.join(local, NAME), null), null);
  assert.deepEqual(fs.readdirSync(local), []);
  // A file where the folder should be: the note cannot be written, and that is all.
  fs.writeFileSync(path.join(local, NAME), "not a folder");
  assert.equal(writeNote(path.join(local, NAME), "moved"), null);
});

// --------------------------------------- the program's own folder is never the data folder

/** A folder as the installer leaves one: the program, its resources, and no data. */
function theProgramIn(folder) {
  fs.mkdirSync(path.join(folder, "resources", "backend"), { recursive: true });
  fs.writeFileSync(path.join(folder, "Saba Center.exe"), "the program");
  fs.writeFileSync(path.join(folder, "resources", "backend", "tgsell-backend.exe"), "its server");
  return folder;
}

test("the program installed where the data folder would be: the data is begun under the old name", () => {
  // The installer lets the folder be chosen and adds the product's name to it: chosen as
  // %LOCALAPPDATA%, the program is in %LOCALAPPDATA%\Saba Center, and an update or an
  // uninstall empties that folder, whole.
  const local = aLocal();
  const program = theProgramIn(path.join(local, NAME));

  const found = dataFolder(local, { program });

  assert.equal(found.folder, path.join(local, NAME_BEFORE), "not among the program's files");
  assert.equal(found.moved, false);
  assert.match(found.said, /is the folder the program itself is installed in, which an update empties$/);
  assert.deepEqual(fs.readdirSync(local), [NAME], "the start makes the folder, as it always did");
  assert.equal(bothFoldersNotice(found), null);
});

test("the program installed where the data folder would be: the data it has stays where it is", () => {
  const local = aLocal();
  const program = theProgramIn(path.join(local, NAME));
  const before = inUse(path.join(local, NAME_BEFORE));
  let asked = 0;
  const { waits, wait } = countedWaits();

  const found = dataFolder(local, { program, wait, rename: () => (asked += 1) });

  assert.equal(found.folder, before);
  assert.equal(found.moved, false);
  assert.equal(asked, 0, "it is never moved in among the program's files");
  assert.deepEqual(waits, [], "and nothing is waited for");
  assert.ok(holds(before));
  assert.ok(fs.existsSync(path.join(program, "Saba Center.exe")));
  assert.equal(fs.existsSync(path.join(program, MOVED_FROM)), false);
});

test("the usual install, in Programs\\Saba Center, is another folder of the same name", () => {
  const local = aLocal();
  const program = theProgramIn(path.join(local, "Programs", NAME));
  inUse(path.join(local, NAME_BEFORE));

  const found = dataFolder(local, { program });

  assert.equal(found.folder, path.join(local, NAME));
  assert.equal(found.moved, true);
  assert.ok(holds(found.folder));
  assert.deepEqual(fs.readdirSync(local).sort(), ["Programs", NAME]);
});

test("a database already in the program's folder is the data all the same", () => {
  // Whatever put it there, the app is given the folder its data is in. The installer and the
  // uninstaller refuse to empty a folder that holds one (`build/installer.nsh`).
  const local = aLocal();
  const program = inUse(theProgramIn(path.join(local, NAME)));

  const found = dataFolder(local, { program });

  assert.deepEqual(found, { folder: program, moved: false, said: null });
});

test("where the program is, unless a test says, is where this process runs from", () => {
  // `node` here, `Saba Center.exe` in the installed app: never a folder of the test's, so every
  // other test in this file is of a PC whose program is installed somewhere else.
  const local = aLocal();
  inUse(path.join(local, NAME_BEFORE));
  assert.notEqual(path.dirname(process.execPath), path.join(local, NAME));

  assert.equal(dataFolder(local).moved, true);
});

// ------------------------------------------------- two databases: the person is told, once

/** Both folders in use, each with its database, and what `dataFolder` makes of them. */
function twoDatabases() {
  const local = aLocal();
  const now = inUse(path.join(local, NAME));
  const before = inUse(path.join(local, NAME_BEFORE));
  return { local, now, before, found: dataFolder(local) };
}

test("two databases: the notice names both folders, which is used and which was left", () => {
  const { now, before, found } = twoDatabases();

  const notice = bothFoldersNotice(found);

  assert.equal(notice.box.message, "Two folders on this PC hold Saba Center data.");
  assert.ok(notice.box.detail.includes(`Saba Center is using this one:\n${now}\n`));
  assert.ok(notice.box.detail.includes(`was left exactly as it is:\n${before}\n`));
  assert.match(notice.box.detail, /Nothing was deleted and nothing was merged\./);
  assert.match(notice.box.detail, /This is shown once\./);
  // One button, and closing the box any other way is the same answer: nothing waits on it.
  assert.deepEqual(notice.box.buttons, ["OK"]);
  assert.equal(notice.box.defaultId, 0);
  assert.equal(notice.box.cancelId, 0);
  assert.equal(fs.existsSync(path.join(now, BOTH_SAID)), false, "nothing is written until it is shown");
});

test("two databases: once shown it is remembered in the folder in use, and not said again", () => {
  const { local, now, before, found } = twoDatabases();

  const remembered = bothFoldersNotice(found, { now: () => new Date("2026-11-30T03:04:05Z") }).remember();

  assert.equal(remembered, true);
  assert.equal(fs.readFileSync(path.join(now, BOTH_SAID), "utf8"), `2026-11-30T03:04:05.000Z ${before}\n`);
  assert.equal(bothFoldersNotice(found), null);
  // The next start finds the same two folders, and has nothing new to say.
  const again = dataFolder(local);
  assert.deepEqual(again.bothHoldData, { inUse: now, leftAsItIs: before });
  assert.equal(bothFoldersNotice(again), null);
  assert.ok(holds(before), "and the folder it was told about is as it was");
});

test("two databases: remembered by the left-alone folder's path, however Windows spells it", () => {
  const { now, before, found } = twoDatabases();
  fs.writeFileSync(path.join(now, BOTH_SAID), `2026-11-30T03:04:05.000Z ${before.toUpperCase()}\r\n`);

  assert.equal(bothFoldersNotice(found), null);

  // Told about another folder is not told about this one.
  fs.writeFileSync(path.join(now, BOTH_SAID), `2026-11-30T03:04:05.000Z ${before}-other\n`);
  assert.notEqual(bothFoldersNotice(found), null);
});

test("two databases: a note that cannot be written is said again, and stops nothing", () => {
  const { now, found } = twoDatabases();
  // Something of that name is in the way, a folder.
  fs.mkdirSync(path.join(now, BOTH_SAID));

  const notice = bothFoldersNotice(found);

  assert.equal(notice.remember(), false);
  assert.notEqual(bothFoldersNotice(found), null);
});

test("no two databases, no notice: a new PC, a move, a refusal, an answer that is not one", () => {
  assert.equal(bothFoldersNotice(dataFolder(aLocal())), null);

  const moved = aLocal();
  inUse(path.join(moved, NAME_BEFORE));
  assert.equal(bothFoldersNotice(dataFolder(moved)), null);

  const refused = aLocal();
  inUse(path.join(refused, NAME_BEFORE));
  const still = dataFolder(refused, {
    rename: () => {
      throw refusal();
    },
    wait: () => {},
  });
  assert.equal(bothFoldersNotice(still), null);

  assert.equal(bothFoldersNotice(null), null);
});
