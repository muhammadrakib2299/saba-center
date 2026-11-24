"use strict";
/**
 * The account files in a folder, checked on this PC before anything is sent (the spec's 6.2,
 * step 1): what the hub would refuse is shown here and then, and never leaves.
 *
 * The importer's rules (`app/hub/account_checks.py`): each account is one `.session` file -- a
 * Telethon session, which is SQLite -- named by its phone number, and at most one `.json`
 * sidecar of the same name. A folder's subfolders are read too, a few levels down.
 */

const fs = require("node:fs/promises");
const path = require("node:path");

const SQLITE_MAGIC = Buffer.from("SQLite format 3\u0000", "latin1");
const MAX_SESSION_BYTES = 16 * 1024 * 1024;
const MAX_SIDECAR_BYTES = 64 * 1024;
const MAX_DEPTH = 4;
const MAX_ACCOUNTS = 100000;

async function walk(folder, depth, out) {
  let entries;
  try {
    entries = await fs.readdir(folder, { withFileTypes: true });
  } catch {
    return;
  }
  for (const entry of entries) {
    const full = path.join(folder, entry.name);
    if (entry.isDirectory()) {
      if (depth < MAX_DEPTH && !entry.name.startsWith(".")) await walk(full, depth + 1, out);
    } else if (entry.isFile()) {
      out.push(full);
    }
  }
}

async function headOf(file, length) {
  const handle = await fs.open(file, "r");
  try {
    const buffer = Buffer.alloc(length);
    const { bytesRead } = await handle.read(buffer, 0, length, 0);
    return buffer.subarray(0, bytesRead);
  } finally {
    await handle.close();
  }
}

/**
 * `{accounts: [{phone, files: [{name, path, size}]}], problems: [{name, reason}]}` -- the folder's
 * accounts as the hub will judge them, and what it would refuse, said plainly.
 */
async function scan(folder) {
  const files = [];
  await walk(folder, 0, files);
  const sessions = new Map();
  const sidecars = new Map();
  for (const file of files) {
    const name = path.basename(file);
    const lower = name.toLowerCase();
    if (lower.endsWith(".session")) sessions.set(file.slice(0, -".session".length), file);
    else if (lower.endsWith(".json")) sidecars.set(file.slice(0, -".json".length), file);
  }
  const accounts = [];
  const problems = [];
  const seen = new Set();
  for (const [stem, sessionPath] of sessions) {
    const name = path.basename(sessionPath);
    const phone = path.basename(stem).replace(/^\+/, "");
    if (!/^[0-9]{6,15}$/.test(phone)) {
      problems.push({ name, reason: "Its name is not a phone number." });
      continue;
    }
    if (seen.has(phone)) {
      problems.push({ name, reason: "The same number is in this folder twice." });
      continue;
    }
    const stat = await fs.stat(sessionPath);
    if (stat.size > MAX_SESSION_BYTES) {
      problems.push({ name, reason: "It is larger than any session." });
      continue;
    }
    const head = await headOf(sessionPath, SQLITE_MAGIC.length);
    if (!head.equals(SQLITE_MAGIC)) {
      problems.push({ name, reason: "It is not a Telethon session." });
      continue;
    }
    const entry = { phone, files: [{ name: `${phone}.session`, path: sessionPath, size: stat.size }] };
    const sidecarPath = sidecars.get(stem);
    if (sidecarPath) {
      const sidecarStat = await fs.stat(sidecarPath);
      if (sidecarStat.size > MAX_SIDECAR_BYTES) {
        problems.push({ name: path.basename(sidecarPath), reason: "It is larger than any sidecar." });
        continue;
      }
      try {
        const parsed = JSON.parse(await fs.readFile(sidecarPath, "utf8"));
        if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) throw new Error();
      } catch {
        problems.push({ name: path.basename(sidecarPath), reason: "It is not a sidecar (JSON)." });
        continue;
      }
      entry.files.push({ name: `${phone}.json`, path: sidecarPath, size: sidecarStat.size });
    }
    seen.add(phone);
    accounts.push(entry);
    if (accounts.length >= MAX_ACCOUNTS) break;
  }
  for (const [stem, sidecarPath] of sidecars) {
    if (!sessions.has(stem)) {
      problems.push({ name: path.basename(sidecarPath), reason: "There is no session file beside it." });
    }
  }
  return { accounts, problems };
}

module.exports = { scan, SQLITE_MAGIC, MAX_ACCOUNTS };
