/*
 * Closing the app stops its server the way Ctrl+C does, and the stop counts as asked for
 * (2026-11-25, D238).
 *
 * The window used to end its server outright as it closed: `kill()`, which on Windows is
 * `TerminateProcess`, so none of the server's own stop ran. A task seconds from done was cut
 * off, and the lock the server kept in its data folder, a pid in a file then, stayed behind at
 * every Exit; once Windows had given that pid to another program, the app would not start.
 * Now, in this order:
 *
 * 1. The mark the next start reads (`worker.STOP_ASKED_FILE`): this stop was asked for, so
 *    whatever was running is given its attempt back (D105). First, because once Windows has
 *    begun a shutdown it may end this process at any moment.
 * 2. The server is asked to stop (`POST /api/v1/system/shutdown`, this machine only), and is
 *    waited for. Its own stop is bounded, one wait after the other: requests still open have
 *    five seconds, and then the worker ten, inside which a running task has its eight
 *    (`serving.py`, `main.py`, `worker.py`).
 * 3. Only a server that cannot be asked, or is still running when the wait is over, is ended
 *    outright, and that is waited for too, so the next start finds it gone.
 *
 * No Electron in here, so `node --test` can hold it (`stop.test.cjs`).
 */
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");

/** The server's name for the mark, in its data folder (`app/server/worker.py`). */
const STOP_MARK = "worker.stop-asked";

/** The longest a stop is waited for before the server is ended outright: the whole of the
 *  server's own stop, five seconds for requests still open and then ten for the worker, and a
 *  second for the process to end. Twelve covered a task's eight only when no request was open;
 *  with one, the eight began up to five seconds late, and a task in its last seconds was ended
 *  outright (install review, second pass). A server still running after this is stuck, and is
 *  ended so that the app closes. */
const STOP_WITHIN_MS = 16_000;

/** The longest the request itself may take. A server that answers at all answers at once. */
const ASK_WITHIN_MS = 2_000;

/** How long a server ended outright is waited for, so the next start does not find it. */
const ENDED_WITHIN_MS = 5_000;

/** Written only while the server is still running: one that died by itself is a crash, and
 *  must count. Never throws, and says whether it was written. */
function writeStopMark(dataDirectory) {
  try {
    fs.writeFileSync(path.join(dataDirectory, STOP_MARK), new Date().toISOString());
    return true;
  } catch {
    // Without the mark the interrupted attempt is counted. Nothing else depends on it.
    return false;
  }
}

/** Still running: no exit code yet, and not ended by a signal either. */
function isRunning(child) {
  return child.exitCode === null && child.signalCode === null;
}

/** True once the process has exited, or false when `withinMs` passed first. */
function exited(child, withinMs) {
  if (!isRunning(child)) return Promise.resolve(true);
  return new Promise((resolve) => {
    const onExit = () => {
      clearTimeout(timer);
      resolve(true);
    };
    const timer = setTimeout(() => {
      child.off("exit", onExit);
      resolve(false);
    }, withinMs);
    child.once("exit", onExit);
  });
}

/** Ask the server to stop. True when it said it would; never rejects. */
function askToStop(host, port, withinMs) {
  return new Promise((resolve) => {
    const request = http.request(
      {
        host,
        port,
        method: "POST",
        path: "/api/v1/system/shutdown",
        // The header every one of the app's own requests carries (`deps.require_local`).
        headers: { "X-Requested-With": "tg-sell", "Content-Length": 0 },
        timeout: withinMs,
      },
      (response) => {
        response.resume();
        resolve(response.statusCode === 200);
      },
    );
    request.once("timeout", () => request.destroy());
    request.once("error", () => resolve(false));
    request.end();
  });
}

/**
 * Stop the server `child` is, listening on `host`:`port`. Resolves with how it ended:
 * "stopped" (by itself, when asked), "ended" (outright) or "gone" (it was not running).
 */
async function stopServer(child, { host, port, withinMs = STOP_WITHIN_MS }) {
  if (!isRunning(child)) return "gone";
  const deadline = Date.now() + withinMs;
  if (port && (await askToStop(host, port, Math.min(ASK_WITHIN_MS, withinMs)))) {
    await exited(child, Math.max(0, deadline - Date.now()));
  }
  if (!isRunning(child)) return "stopped";
  child.kill();
  await exited(child, ENDED_WITHIN_MS);
  return "ended";
}

module.exports = { STOP_MARK, STOP_WITHIN_MS, isRunning, stopServer, writeStopMark };
