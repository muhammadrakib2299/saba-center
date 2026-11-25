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

const { BAND, FILE, choosePort, remembered } = require("./port.cjs");

const HOST = "127.0.0.1";

/** Windows as a stand-in: every port is free but the ones named. */
function freeBut(...taken) {
  const refused = new Set(taken);
  const asked = [];
  const isFree = async (port) => {
    asked.push(port);
    return !refused.has(port);
  };
  return { isFree, asked };
}

function inTheBand(port) {
  return port >= BAND.first && port <= BAND.last;
}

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

// ------------------------------------------------------------- the band (install review, A10)

test("the band is below Windows' dynamic range, where reservations move at each boot", () => {
  assert.ok(BAND.first >= 1024 && BAND.first <= BAND.last);
  assert.ok(BAND.last < 49152, "49152 and up is the range listen(0) takes from");
});

test("a first start takes the band's first free port, and writes it down", async () => {
  const folder = aFolder();
  const windows = freeBut();

  const port = await choosePort(folder, HOST, { isFree: windows.isFree });

  assert.equal(port, BAND.first);
  assert.equal(remembered(folder), BAND.first);
});

test("a port remembered before the band is still asked for first, so the address stays", async () => {
  const folder = aFolder();
  fs.writeFileSync(path.join(folder, FILE), "52341");
  const windows = freeBut();

  assert.equal(await choosePort(folder, HOST, { isFree: windows.isFree }), 52341);
  assert.deepEqual(windows.asked, [52341]);
});

test("a remembered port that is refused gives way to the band, in order", async () => {
  const folder = aFolder();
  fs.writeFileSync(path.join(folder, FILE), "52341");
  // Reserved since the last boot, as Hyper-V does, and the band's first two in use.
  const windows = freeBut(52341, BAND.first, BAND.first + 1);

  const port = await choosePort(folder, HOST, { isFree: windows.isFree });

  assert.equal(port, BAND.first + 2);
  assert.equal(remembered(folder), BAND.first + 2);
  assert.deepEqual(windows.asked, [52341, BAND.first, BAND.first + 1, BAND.first + 2]);
});

test("a remembered port in the band that is refused is not asked for twice", async () => {
  const folder = aFolder();
  fs.writeFileSync(path.join(folder, FILE), String(BAND.first));
  const windows = freeBut(BAND.first);

  assert.equal(await choosePort(folder, HOST, { isFree: windows.isFree }), BAND.first + 1);
  assert.deepEqual(windows.asked, [BAND.first, BAND.first + 1]);
});

test("only when the whole band is taken is Windows asked for any free port", async () => {
  const folder = aFolder();
  const taken = [];
  for (let port = BAND.first; port <= BAND.last; port += 1) taken.push(port);
  const windows = freeBut(...taken);

  const port = await choosePort(folder, HOST, { isFree: windows.isFree });

  assert.ok(!inTheBand(port), `${port} is in the band`);
  assert.ok(port >= 1024 && port <= 65535);
  assert.equal(remembered(folder), port);
});

test("on this machine, a first start's port is in the band", async () => {
  // Real sockets: the band is not wholly taken on a machine that runs the tests.
  const folder = aFolder();

  assert.ok(inTheBand(await choosePort(folder, HOST)));
});
