"use strict";

/**
 * Saba Center updating itself (the owner, 2026-11-29: "who's user are installed the saba center
 * exe also they get update new versions workflows").
 *
 * The server downloads a newer installer through this installation's own session and keeps it
 * only when its size and SHA-256 are the ones the website named (`app/server/services/
 * updates.py`). This window asks its server every half minute whether one is ready (`GET
 * /api/v1/system/update`, this machine only), checks the file's SHA-256 again here -- what it
 * runs is what the website named, whatever the server said -- and, once the server has stopped,
 * runs it as a silent update: after *Restart to update*, opening the new version
 * (`--force-run`); when the app was simply closed, without one, so the next start is the new
 * version. The installer stops what is left of the app, keeps the data and a copy of the
 * database (D241), and with `--updated` asks nothing (`build/installer.nsh`).
 *
 * No Electron here, so `node --test` runs it as it is.
 */

const crypto = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");

/** How often the window asks its server: often enough that *Update now* on the sign-in screen
 *  closes the app within seconds (2026-12-09), cheap because a file already read is not hashed
 *  again (`rememberingVerifier`). */
const POLL_MS = 5_000;

/** What the server says of an update: `{ ready, version, path, sha256, install }`, or
 *  `{ ready: false }` for no answer, a refusal or anything that is not one. */
function askServer(host, port, { request = http.request, timeoutMs = 5_000 } = {}) {
  return new Promise((resolve) => {
    const nothing = { ready: false };
    const asked = request(
      {
        host,
        port,
        path: "/api/v1/system/update",
        method: "GET",
        headers: { Accept: "application/json", "X-Requested-With": "tg-sell" },
        timeout: timeoutMs,
      },
      (response) => {
        let body = "";
        response.setEncoding("utf8");
        response.on("data", (chunk) => {
          body += chunk;
        });
        response.on("end", () => {
          if (response.statusCode !== 200) return resolve(nothing);
          try {
            const said = JSON.parse(body);
            resolve(said && typeof said === "object" && !Array.isArray(said) ? said : nothing);
          } catch {
            resolve(nothing);
          }
        });
        response.on("error", () => resolve(nothing));
      },
    );
    asked.on("timeout", () => {
      asked.destroy();
      resolve(nothing);
    });
    asked.on("error", () => resolve(nothing));
    asked.end();
  });
}

/** The SHA-256 of a file, in hex. */
function sha256Of(file) {
  return new Promise((resolve, reject) => {
    const hash = crypto.createHash("sha256");
    fs.createReadStream(file)
      .on("error", reject)
      .on("data", (chunk) => hash.update(chunk))
      .on("end", () => resolve(hash.digest("hex")));
  });
}

/** Whether ``state`` names an installer that is there and is the bytes the website named: an
 *  `.exe`, whose SHA-256, read here, is the one the server was given. */
async function verified(state, { hash = sha256Of } = {}) {
  if (!state || state.ready !== true) return false;
  if (typeof state.path !== "string" || !/\.exe$/i.test(state.path)) return false;
  if (typeof state.sha256 !== "string" || !/^[0-9a-f]{64}$/i.test(state.sha256)) return false;
  try {
    return (await hash(state.path)) === state.sha256.toLowerCase();
  } catch {
    return false;
  }
}

/**
 * `verified`, remembering what it has already read (2026-12-09). The window asks every few
 * seconds, and an installer is about 144 MB: reading it whole each time, for as long as an update
 * waits, was the window's own load on the disk. A file is read again only when its path, size,
 * modification time or the SHA-256 it should have changes -- anything that could make it other
 * bytes.
 */
function rememberingVerifier({ hash = sha256Of, stat = (file) => fs.promises.stat(file) } = {}) {
  let known = null;
  return async (state) => {
    if (!state || state.ready !== true || typeof state.path !== "string") return false;
    let info;
    try {
      info = await stat(state.path);
    } catch {
      return false;
    }
    const key = `${state.path}|${info.size}|${info.mtimeMs}|${String(state.sha256).toLowerCase()}`;
    if (known && known.key === key) return known.ok;
    const ok = await verified(state, { hash });
    known = { key, ok };
    return ok;
  };
}

/** Start the installer as a silent update, apart from this process so that it outlives it.
 *  Answers the arguments it was given. */
function runInstaller(file, { relaunch = false, spawn = require("node:child_process").spawn } = {}) {
  const args = ["/S", "--updated"];
  if (relaunch) args.push("--force-run");
  const child = spawn(file, args, { detached: true, stdio: "ignore", windowsHide: false });
  child.unref();
  return args;
}

module.exports = { POLL_MS, askServer, sha256Of, verified, rememberingVerifier, runInstaller };
