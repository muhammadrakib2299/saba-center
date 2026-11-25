/*
 * Closing the app asks its server to stop, and ends it outright only when it has not
 * (`stop.cjs`).
 *
 *   node --test desktop/
 *
 * Run by `scripts/build_installer.py` before anything is wrapped. The servers here are small
 * stand-ins, each its own process, that answer the one request the window sends.
 */
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const http = require("node:http");
const net = require("node:net");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const { STOP_MARK, isRunning, stopServer, writeStopMark } = require("./stop.cjs");

const HOST = "127.0.0.1";

/** A server that answers the window's request as the real one allows it, and only that:
 *  "stops" exits a moment after it answers, "stays" answers and runs on, "hangs" never
 *  answers. Anything else is refused, as `deps.require_local` refuses it. */
const A_SERVER = `
const http = require("node:http");
const how = process.argv[1];
const server = http.createServer((request, response) => {
  const asked =
    request.method === "POST" &&
    request.url === "/api/v1/system/shutdown" &&
    request.headers["x-requested-with"] === "tg-sell";
  if (!asked) return void response.writeHead(403).end();
  if (how === "hangs") return;
  response.writeHead(200, { "Content-Type": "application/json" });
  response.end('{"ok":true,"action":"stopping"}');
  if (how === "stops") setTimeout(() => process.exit(0), 200);
});
server.listen(0, "127.0.0.1", () => console.log(server.address().port));
`;

/** A server started as \`how\`, once it listens: the process, and its port. */
function aServer(how) {
  const child = spawn(process.execPath, ["-e", A_SERVER, how], {
    stdio: ["ignore", "pipe", "inherit"],
  });
  return new Promise((resolve, reject) => {
    child.stdout.once("data", (line) => resolve({ child, port: Number(String(line).trim()) }));
    child.once("exit", (code) => reject(new Error(`the server exited first (${code})`)));
  });
}

/** A process that is running and listens on nothing. */
function aProcessThatListensOnNothing() {
  return spawn(process.execPath, ["-e", "setTimeout(() => {}, 120000)"], { stdio: "ignore" });
}

function aPortNobodyListensOn() {
  return new Promise((resolve) => {
    const server = net.createServer();
    server.listen(0, HOST, () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
  });
}

function hasExited(child) {
  return new Promise((resolve) => {
    if (!isRunning(child)) return resolve();
    child.once("exit", () => resolve());
  });
}

// ------------------------------------------------------------------------------- the mark

test("the mark is written where the server reads it", () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "saba-center-stop-"));

  assert.equal(writeStopMark(folder), true);

  const written = fs.readFileSync(path.join(folder, "worker.stop-asked"), "utf8");
  assert.equal(STOP_MARK, "worker.stop-asked");
  assert.ok(!Number.isNaN(Date.parse(written)), written);
});

test("a mark that cannot be written is not an error", () => {
  const nowhere = path.join(os.tmpdir(), "saba-center-stop-not-there", "data");

  assert.equal(writeStopMark(nowhere), false);
});

// ------------------------------------------------------------------------------- the stop

test("a server that stops when asked is waited for, not ended", async () => {
  const { child, port } = await aServer("stops");

  assert.equal(await stopServer(child, { host: HOST, port }), "stopped");
  assert.equal(child.exitCode, 0);
  assert.equal(child.signalCode, null);
});

test("a server still running when the wait is over is ended outright", async () => {
  const { child, port } = await aServer("stays");
  const began = Date.now();

  assert.equal(await stopServer(child, { host: HOST, port, withinMs: 600 }), "ended");
  assert.ok(Date.now() - began >= 550, "it was given its time first");
  assert.equal(isRunning(child), false, "and it is gone before the app quits");
});

test("a server that cannot be asked is ended at once", async () => {
  const child = aProcessThatListensOnNothing();
  const port = await aPortNobodyListensOn();
  const began = Date.now();

  assert.equal(await stopServer(child, { host: HOST, port, withinMs: 10_000 }), "ended");
  assert.ok(Date.now() - began < 5_000, "no wait for a stop nobody heard");
  assert.equal(isRunning(child), false);
});

test("a server that never answers is ended within the wait", async () => {
  const { child, port } = await aServer("hangs");
  const began = Date.now();

  assert.equal(await stopServer(child, { host: HOST, port, withinMs: 800 }), "ended");
  assert.ok(Date.now() - began < 800 + 5_000);
  assert.equal(isRunning(child), false);
});

test("a server that is gone already is left alone, and nothing is asked", async () => {
  const asked = [];
  const listener = http.createServer((request, response) => {
    asked.push(request.url);
    response.end();
  });
  await new Promise((resolve) => listener.listen(0, HOST, resolve));
  const child = spawn(process.execPath, ["-e", "process.exit(3)"], { stdio: "ignore" });
  await hasExited(child);

  try {
    assert.equal(await stopServer(child, { host: HOST, port: listener.address().port }), "gone");
    assert.deepEqual(asked, []);
  } finally {
    await new Promise((resolve) => listener.close(resolve));
  }
});
