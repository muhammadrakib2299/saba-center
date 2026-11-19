/*
 * The desktop window asks for the same port at every start (`port.cjs`).
 *
 *   node --test desktop/
 *
 * Run by `scripts/build_installer.py` before anything is wrapped.
 */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const net = require("node:net");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const { FILE, choosePort, remembered } = require("./port.cjs");

const HOST = "127.0.0.1";

function aFolder() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "saba-center-port-"));
}

function listenOn(port) {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once("error", reject);
    server.listen(port, HOST, () => resolve(server));
  });
}

test("the first start finds a port and writes it down", async () => {
  const folder = aFolder();

  const port = await choosePort(folder, HOST);

  assert.ok(port >= 1024 && port <= 65535);
  assert.equal(fs.readFileSync(path.join(folder, FILE), "utf8"), String(port));
  assert.equal(remembered(folder), port);
});

test("the next start asks for the same one, so the page's address is the same", async () => {
  const folder = aFolder();
  const first = await choosePort(folder, HOST);

  assert.equal(await choosePort(folder, HOST), first);
  assert.equal(await choosePort(folder, HOST), first);
});

test("a port something else has taken is left, and the new one is remembered", async () => {
  const folder = aFolder();
  const first = await choosePort(folder, HOST);
  const somebodyElse = await listenOn(first);

  try {
    const second = await choosePort(folder, HOST);

    assert.notEqual(second, first);
    assert.equal(remembered(folder), second);
  } finally {
    await new Promise((resolve) => somebodyElse.close(resolve));
  }
});

test("a folder that is not there yet is made", async () => {
  const folder = path.join(aFolder(), "TG Sell Automations");

  const port = await choosePort(folder, HOST);

  assert.equal(remembered(folder), port);
});

test("what is not a port is not asked for", async () => {
  for (const written of ["", "abc", "80", "99999", "8765 --inspect", "-1", "87.65"]) {
    const folder = aFolder();
    fs.writeFileSync(path.join(folder, FILE), written);

    assert.equal(remembered(folder), null, JSON.stringify(written));
    // And a start still gets a port, written over what was there.
    assert.equal(remembered(folder), null);
    const port = await choosePort(folder, HOST);
    assert.equal(remembered(folder), port);
  }
});

test("a line break after the number, as an editor leaves one, is still the number", () => {
  const folder = aFolder();
  fs.writeFileSync(path.join(folder, FILE), "18765\r\n");

  assert.equal(remembered(folder), 18765);
});
