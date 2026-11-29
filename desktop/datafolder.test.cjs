/*
 * The app's data folder is `%LOCALAPPDATA%\Saba Center`, and a folder under the name before it
 * is moved there the first time the app starts (`datafolder.cjs`).
 *
 *   node --test desktop/
 *
 * Run by `scripts/build_installer.py` before anything is wrapped. Real folders in the system's
 * temporary one: the move is the file system's own rename, and what matters is what it leaves.
 */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const { NAME, NAME_BEFORE, NOTES, dataFolder, writeNote } = require("./datafolder.cjs");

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
  const refused = () => {
    throw Object.assign(new Error("EBUSY: resource busy or locked"), { code: "EBUSY" });
  };

  const found = dataFolder(local, { rename: refused });

  assert.equal(found.folder, before, "the app opens the data it has");
  assert.equal(found.moved, false);
  assert.match(found.said, /EBUSY/);
  assert.match(found.said, /next start/);
  assert.ok(holds(before));
  assert.equal(fs.existsSync(path.join(local, NAME)), false, "no second, empty folder is begun");

  assert.equal(dataFolder(local).folder, path.join(local, NAME), "the next start moves it");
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

  const found = dataFolder(local);

  assert.equal(found.folder, path.join(local, NAME));
  assert.equal(found.moved, false);
  assert.match(found.said, /left as it is/);
  assert.ok(holds(before), "never deleted: a person may have put it back there");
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
