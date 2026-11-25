/*
 * The port the local service listens on, kept from one start to the next (2026-11-19).
 *
 * The interface keeps what a person chose in the browser's own storage: dark or light, the
 * rail folded, each table's columns, which notices were read, the tour already taken. A
 * browser files that under the page's address, and the port is part of the address. The
 * window used to ask for any free port at every start, so every start was a new address and
 * the installed app had forgotten all of it. (`start.bat` never had this: its port is fixed.)
 *
 * So the port that was free the first time is written beside the data folder and asked for
 * again. Only when something else has taken it is another found, and remembered in its place.
 *
 * Where another is found (2026-11-25, install review, startup A10): in a band of the app's own,
 * below Windows' dynamic range. The first port was Windows' answer to "any free port", and that
 * answer comes from the dynamic range, 49152 and up, where Hyper-V, WSL2 and Docker reserve blocks
 * that can move at each boot (`netsh int ipv4 show excludedportrange protocol=tcp`). A port
 * remembered there could be refused after a restart, and with it went everything kept under the
 * old address, the *Keep me signed in* tick among them. A port remembered before this is still
 * asked for first, so an installed copy keeps its address for as long as that port is free.
 *
 * No Electron in here, so `node --test` can hold it (`port.test.cjs`).
 */
const fs = require("node:fs");
const net = require("node:net");
const path = require("node:path");

/** Beside `data\`, not in it: that folder is the server's, and this is the window's. */
const FILE = "desktop-port";

/** Where a port is looked for, in order, when the remembered one is not there or not free.
 *  Below the dynamic range; only when every one is taken is Windows asked for any free port. */
const BAND = Object.freeze({ first: 18765, last: 18864 });

function isFree(port, host) {
  return new Promise((resolve) => {
    const server = net.createServer();
    server.once("error", () => resolve(false));
    server.listen(port, host, () => server.close(() => resolve(true)));
  });
}

function anyFreePort(host) {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once("error", reject);
    server.listen(0, host, () => {
      const { port } = server.address();
      server.close((error) => (error ? reject(error) : resolve(port)));
    });
  });
}

/** The port written down, or null: nothing written, or something that is not a port a
 *  program without Administrator rights may listen on. */
function remembered(directory) {
  try {
    const written = fs.readFileSync(path.join(directory, FILE), "utf8").trim();
    if (!/^\d{4,5}$/.test(written)) return null;
    const port = Number(written);
    return port >= 1024 && port <= 65535 ? port : null;
  } catch {
    return null;
  }
}

/** The port to listen on: the remembered one while it is free, else the band's first free one,
 *  else any; whichever it is, remembered. `isFree` is replaced only by the tests. */
async function choosePort(directory, host, { isFree: free = isFree } = {}) {
  const before = remembered(directory);
  if (before !== null && (await free(before, host))) return before;
  let port = null;
  for (let candidate = BAND.first; port === null && candidate <= BAND.last; candidate += 1) {
    if (candidate !== before && (await free(candidate, host))) port = candidate;
  }
  if (port === null) port = await anyFreePort(host);
  try {
    fs.mkdirSync(directory, { recursive: true });
    fs.writeFileSync(path.join(directory, FILE), String(port));
  } catch {
    // Not written: the next start finds a port again and tries again. Nothing else reads it.
  }
  return port;
}

module.exports = { BAND, FILE, choosePort, remembered };
