/*
 * The fuses `scripts/after-pack.cjs` flips in the packaged program (install review, installer
 * A12), run as electron-builder runs it, against a file laid out as Electron's fuse wire is: the
 * sentinel, the wire's version and length, and a byte a fuse, "0" off and "1" on.
 *
 *   node --test desktop/
 *
 * Run by `scripts/build_installer.py` after `npm ci`, as it needs `@electron/fuses`, a
 * devDependency. Without it the tests are skipped and say why.
 */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

let skip = false;
try {
  require.resolve("@electron/fuses");
} catch {
  skip = "@electron/fuses is not installed here: run npm ci in desktop/ first";
}

const SENTINEL = "dL7pKGdnNz796PbbjQWNKmHXBZaB9tsX";
const BEFORE = "MZ the program's own bytes ";
const AFTER = " and more of them";
/** The fuses in the wire's order, as an Electron of this generation ships them. */
const SHIPPED = [
  ["RunAsNode", "1"],
  ["EnableCookieEncryption", "0"],
  ["EnableNodeOptionsEnvironmentVariable", "1"],
  ["EnableNodeCliInspectArguments", "1"],
  ["EnableEmbeddedAsarIntegrityValidation", "0"],
  ["OnlyLoadAppFromAsar", "0"],
  ["LoadBrowserProcessSpecificV8Snapshot", "0"],
  ["GrantFileProtocolExtraPrivileges", "1"],
  ["WasmTrapHandlers", "1"],
];

/** A folder as electron-builder leaves it for the hook: the program, with its fuse wire or not. */
function packedFolder(t, { wire = true } = {}) {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "saba-center-fuses-"));
  t.after(() => fs.rmSync(folder, { recursive: true, force: true }));
  const fuses = wire
    ? SENTINEL + String.fromCharCode(1, SHIPPED.length) + SHIPPED.map(([, state]) => state).join("")
    : "";
  fs.writeFileSync(path.join(folder, "Saba Center.exe"), Buffer.from(BEFORE + fuses + AFTER, "latin1"));
  return folder;
}

/** What electron-builder hands the hook, as much of it as the hook reads. */
function packed(folder) {
  return {
    appOutDir: folder,
    electronPlatformName: "win32",
    packager: { appInfo: { productFilename: "Saba Center" }, executableName: "saba-center" },
  };
}

function program(folder) {
  return fs.readFileSync(path.join(folder, "Saba Center.exe")).toString("latin1");
}

/** Each fuse's state in the packed program, by name. */
function fusesOf(folder) {
  const at = program(folder).indexOf(SENTINEL) + SENTINEL.length + 2;
  return Object.fromEntries(SHIPPED.map(([name], index) => [name, program(folder)[at + index]]));
}

test("the packed program cannot be run as Node, handed code or attached to", { skip }, async (t) => {
  const afterPack = require("./scripts/after-pack.cjs");
  const folder = packedFolder(t);

  await afterPack(packed(folder));

  const fuses = fusesOf(folder);
  assert.equal(fuses.RunAsNode, "0");
  assert.equal(fuses.EnableNodeOptionsEnvironmentVariable, "0");
  assert.equal(fuses.EnableNodeCliInspectArguments, "0");
  // Its own app.asar alone, its cookies encrypted, no file:// privileges.
  assert.equal(fuses.OnlyLoadAppFromAsar, "1");
  assert.equal(fuses.EnableCookieEncryption, "1");
  assert.equal(fuses.GrantFileProtocolExtraPrivileges, "0");
});

test("what the hook does not name is left as Electron ships it", { skip }, async (t) => {
  const afterPack = require("./scripts/after-pack.cjs");
  const folder = packedFolder(t);

  await afterPack(packed(folder));

  const fuses = fusesOf(folder);
  // The asar's integrity check waits for code signing (H-60).
  assert.equal(fuses.EnableEmbeddedAsarIntegrityValidation, "0");
  assert.equal(fuses.LoadBrowserProcessSpecificV8Snapshot, "0");
  assert.equal(fuses.WasmTrapHandlers, "1");
  assert.ok(program(folder).startsWith(BEFORE) && program(folder).endsWith(AFTER));
});

test("a program whose fuses cannot be found stops the build", { skip }, async (t) => {
  const afterPack = require("./scripts/after-pack.cjs");
  const folder = packedFolder(t, { wire: false });

  // electron-builder stops on a hook that throws: no installer is made of a program without them.
  await assert.rejects(afterPack(packed(folder)), /Could not find sentinel/);
  assert.equal(program(folder), BEFORE + AFTER);
});
