"use strict";
/**
 * Sending a folder's accounts to the hub (the spec's 6.2), through an outbox on this PC.
 *
 * 1. Every account's files are bundled and **sealed** to the hub's signed intake key, and the
 *    ciphertext is written to the outbox as `fNNNNN.sealed` -- no number in any name (D222) --
 *    one folder per batch, small enough for the hub's limits. A batch's `manifest.json` is
 *    written last, so a folder with one is a whole batch; a folder without one is thrown away.
 * 2. Each batch is opened at the hub with its manifest -- the same id and manifest find the
 *    same batch, so opening again after a crash is safe -- and its files go up in pieces,
 *    resuming where the hub got to. `progress.json` remembers how many files are up.
 * 3. The batch is committed, and its folder deleted: the hub has every byte.
 *
 * A closed app, a lost connection, a hub that says "not now": the outbox keeps the batch, and
 * it is sent the next time. Nothing in the outbox can be read without the hub's intake key.
 */

const crypto = require("node:crypto");
const fs = require("node:fs/promises");
const path = require("node:path");
const { bundle, seal } = require("./seal.cjs");

const PIECE = 4 * 1024 * 1024;
//: Well inside the hub's own limits (100,000 files and 2 GiB a batch).
const BATCH_ACCOUNTS = 5000;
const BATCH_BYTES = 1024 * 1024 * 1024;
const MANIFEST = "manifest.json";
const PROGRESS = "progress.json";
//: Which number each sealed file holds, for this PC alone: the hub never learns a file's name,
//: so this is how a batch's problems are shown by number. Kept for the newest batches only.
const INDEX = "index.json";
const INDEXES_KEPT = 300;
const NOTE_MAX = 200;
const BATCH_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

class SendError extends Error {
  constructor(message, { code = "" } = {}) {
    super(message);
    this.code = code;
  }
}

/** A UUID version 7 (time-ordered), as the spec asks of a batch id. */
function uuid7() {
  const bytes = crypto.randomBytes(16);
  const ms = BigInt(Date.now());
  for (let i = 0; i < 6; i += 1) bytes[i] = Number((ms >> BigInt(8 * (5 - i))) & 0xffn);
  bytes[6] = (bytes[6] & 0x0f) | 0x70;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = bytes.toString("hex");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

/** The accounts, cut into batches of at most `BATCH_ACCOUNTS` and about `BATCH_BYTES`. */
function batchesOf(accounts, { most = BATCH_ACCOUNTS, bytes: limit = BATCH_BYTES } = {}) {
  const out = [];
  let current = [];
  let bytes = 0;
  for (const account of accounts) {
    const size = account.files.reduce((sum, file) => sum + file.size, 0) + 512;
    if (current.length && (current.length >= most || bytes + size > limit)) {
      out.push(current);
      current = [];
      bytes = 0;
    }
    current.push(account);
    bytes += size;
  }
  if (current.length) out.push(current);
  return out;
}

function sha256(data) {
  return crypto.createHash("sha256").update(data).digest("hex");
}

async function writeJson(file, value) {
  const temp = `${file}.tmp`;
  await fs.writeFile(temp, JSON.stringify(value));
  await fs.rename(temp, file);
}

async function readJson(file) {
  try {
    return JSON.parse(await fs.readFile(file, "utf8"));
  } catch {
    return null;
  }
}

function cleanNote(note) {
  const text = typeof note === "string" ? note.replace(/[\u0000-\u001f\u007f]/g, " ").trim() : "";
  return text ? text.slice(0, NOTE_MAX) : null;
}

/** One batch of accounts sealed into a new folder of the outbox. Returns the folder. */
async function sealBatch({ accounts, key, outbox, note = null, progress = () => {}, batch = 1, batches = 1 }) {
  const batchId = uuid7();
  const folder = path.join(outbox, batchId);
  await fs.mkdir(folder, { recursive: true });
  try {
    const files = [];
    for (let index = 0; index < accounts.length; index += 1) {
      const parts = [];
      for (const file of accounts[index].files) {
        parts.push({ name: file.name, data: await fs.readFile(file.path) });
      }
      const sealed = seal(bundle(parts), key.publicKey, key.kid);
      const name = `f${String(index).padStart(5, "0")}.sealed`;
      await fs.writeFile(path.join(folder, name), sealed);
      files.push({ name, size: sealed.length, sha256: sha256(sealed) });
      progress({ step: "sealing", done: index + 1, total: accounts.length, batch, batches });
    }
    await writeJson(path.join(folder, INDEX), { phones: accounts.map((account) => account.phone) });
    await writeJson(path.join(folder, MANIFEST), {
      v: 1,
      batch_id: batchId,
      note: cleanNote(note),
      accounts: accounts.length,
      files,
      made_at: new Date().toISOString(),
    });
  } catch (error) {
    await fs.rm(folder, { recursive: true, force: true });
    if (error && error.code === "ENOENT") {
      throw new SendError("A file was moved or deleted while it was being sealed. Choose the folder again.", {
        code: "MOVED",
      });
    }
    throw error;
  }
  return folder;
}

/** One sealed file up to the hub, from `start`, in pieces; resumes where the hub says it is. */
async function uploadFile(hub, batchId, position, data, start = 0) {
  let at = start;
  let checksumRetried = false;
  let stalled = 0;
  while (at < data.length) {
    const piece = data.subarray(at, Math.min(at + PIECE, data.length));
    let answer;
    try {
      answer = await hub.putPiece(batchId, position, piece, at, data.length);
    } catch (error) {
      if (error.code === "OUT_OF_ORDER" && Number.isInteger(error.details && error.details.received)) {
        at = error.details.received; // the hub has a different amount: go on from there
        stalled += 1;
        if (stalled > 3) throw error;
        continue;
      }
      if (error.code === "CHECKSUM" && !checksumRetried) {
        checksumRetried = true; // changed on the way: the hub starts the file again, once
        at = 0;
        continue;
      }
      throw error;
    }
    const next = answer.state === "pending" ? Number(answer.received) : data.length;
    if (!(next > at)) {
      stalled += 1;
      if (stalled > 3) throw new SendError("The hub is not taking this file. Try again later.", { code: "STALLED" });
    } else {
      stalled = 0;
    }
    at = Math.max(next, 0);
  }
}

/** The batches waiting in the outbox, oldest first: `[{folder, batchId, accounts, bytes, note, madeAt}]`.
 *  A folder without a manifest is half a batch, from a seal that did not finish, and is removed. */
async function waiting(outbox) {
  let entries;
  try {
    entries = await fs.readdir(outbox, { withFileTypes: true });
  } catch {
    return [];
  }
  const found = [];
  for (const entry of entries) {
    if (!entry.isDirectory() || !BATCH_ID.test(entry.name)) continue;
    const folder = path.join(outbox, entry.name);
    const manifest = await readJson(path.join(folder, MANIFEST));
    if (!manifest || manifest.batch_id !== entry.name || !Array.isArray(manifest.files)) {
      await fs.rm(folder, { recursive: true, force: true });
      continue;
    }
    const sent = (await readJson(path.join(folder, PROGRESS))) || {};
    found.push({
      folder,
      batchId: manifest.batch_id,
      accounts: manifest.accounts || manifest.files.length,
      bytes: manifest.files.reduce((sum, file) => sum + file.size, 0),
      note: manifest.note || null,
      madeAt: manifest.made_at || null,
      filesUp: Number(sent.done) || 0,
    });
  }
  found.sort((a, b) => String(a.batchId).localeCompare(String(b.batchId)));
  return found;
}

/** The numbers of a sent batch's files, in order, or null when this PC has none. */
async function phonesOf(sentDir, batchId) {
  if (!sentDir || !BATCH_ID.test(String(batchId))) return null;
  const index = await readJson(path.join(sentDir, `${batchId}.json`));
  return index && Array.isArray(index.phones) ? index.phones : null;
}

/** A batch's index kept once it is committed; only the newest `INDEXES_KEPT` stay. */
async function keepIndex(folder, sentDir, batchId) {
  if (!sentDir) return;
  const index = await readJson(path.join(folder, INDEX));
  if (!index) return;
  await fs.mkdir(sentDir, { recursive: true });
  await writeJson(path.join(sentDir, `${batchId}.json`), index);
  const names = (await fs.readdir(sentDir)).filter((name) => BATCH_ID.test(name.replace(/\.json$/, ""))).sort();
  for (const name of names.slice(0, Math.max(names.length - INDEXES_KEPT, 0))) {
    await fs.rm(path.join(sentDir, name), { force: true });
  }
}

/** One batch of the outbox delivered: opened (again), its files up, committed, its folder
 *  deleted. Returns the hub's status of the batch. */
async function deliver(hub, folder, progress = () => {}, { batch = 1, batches = 1, sentDir = null } = {}) {
  const manifest = await readJson(path.join(folder, MANIFEST));
  if (!manifest) throw new SendError("This batch is not whole. It was removed; choose the folder again.");
  const progressFile = path.join(folder, PROGRESS);
  const remembered = (await readJson(progressFile)) || {};
  const batchId = manifest.batch_id;
  const files = manifest.files;
  const total = files.reduce((sum, file) => sum + file.size, 0);
  const status = await hub.openBatch(batchId, files, manifest.note);
  if (status.state && status.state !== "open") {
    // Committed before -- the app stopped before it could tidy up.
    await keepIndex(folder, sentDir, batchId);
    await fs.rm(folder, { recursive: true, force: true });
    return status;
  }
  let done = Math.min(Math.max(Number(remembered.done) || 0, 0), files.length);
  let sent = files.slice(0, done).reduce((sum, file) => sum + file.size, 0);
  // Sent before, in part: the hub is asked where each file is until one is still to come, so
  // nothing it has is sent twice.
  const pendingAtHub = status.files && Number.isInteger(status.files.pending) ? status.files.pending : files.length;
  let probing = remembered.done !== undefined || pendingAtHub < files.length;
  progress({ step: "sending", done: sent, total, batch, batches });
  for (let position = done; position < files.length; position += 1) {
    const file = files[position];
    let start = 0;
    if (probing) {
      const where = await hub.where(batchId, position);
      if (where.state !== "pending") {
        sent += file.size;
        done = position + 1;
        progress({ step: "sending", done: sent, total, batch, batches });
        continue;
      }
      start = Number(where.received) || 0;
      probing = false;
    }
    let data;
    try {
      data = await fs.readFile(path.join(folder, file.name));
    } catch {
      throw new SendError("A sealed file is missing from the outbox. Discard this batch and send the folder again.", {
        code: "OUTBOX_DAMAGED",
      });
    }
    if (data.length !== file.size || sha256(data) !== file.sha256) {
      throw new SendError("A sealed file in the outbox was changed. Discard this batch and send the folder again.", {
        code: "OUTBOX_DAMAGED",
      });
    }
    await uploadFile(hub, batchId, position, data, start);
    sent += file.size;
    done = position + 1;
    if (done % 20 === 0 || done === files.length) await writeJson(progressFile, { done });
    progress({ step: "sending", done: sent, total, batch, batches });
  }
  progress({ step: "committing", done: total, total, batch, batches });
  const answer = await hub.commit(batchId);
  await keepIndex(folder, sentDir, batchId);
  await fs.rm(folder, { recursive: true, force: true });
  return answer;
}

/** Every batch in the outbox delivered, oldest first. Stops at the first that cannot be. */
async function deliverWaiting(hub, outbox, progress = () => {}, { sentDir = null } = {}) {
  const queue = await waiting(outbox);
  const results = [];
  for (let index = 0; index < queue.length; index += 1) {
    results.push(await deliver(hub, queue[index].folder, progress, { batch: index + 1, batches: queue.length, sentDir }));
  }
  return results;
}

/**
 * Sends `accounts` (from `scan`): sealed into the outbox, then everything in the outbox
 * delivered. `progress({step, done, total, batch, batches})` is told as it goes.
 */
async function sendAccounts({ hub, accounts, outbox, note = null, progress = () => {}, sentDir = null }) {
  if (!accounts.length) throw new SendError("There are no accounts to send.");
  const key = await hub.intakeKey();
  await fs.mkdir(outbox, { recursive: true });
  const groups = batchesOf(accounts);
  for (let index = 0; index < groups.length; index += 1) {
    await sealBatch({ accounts: groups[index], key, outbox, note, progress, batch: index + 1, batches: groups.length });
  }
  return deliverWaiting(hub, outbox, progress, { sentDir });
}

/** A waiting batch let go: the hub told (if it was opened there), the folder deleted. */
async function discard(hub, outbox, batchId) {
  if (!BATCH_ID.test(String(batchId))) throw new SendError("There is no such batch.");
  const folder = path.join(outbox, batchId);
  try {
    await hub.abandon(batchId);
  } catch (error) {
    // Never opened there, or committed already: either way, nothing to let go at the hub.
    if (!["NOT_FOUND", "NOT_OPEN"].includes(error.code) && error.status !== 404) throw error;
  }
  await fs.rm(folder, { recursive: true, force: true });
}

module.exports = {
  sendAccounts,
  deliver,
  deliverWaiting,
  waiting,
  discard,
  phonesOf,
  sealBatch,
  uploadFile,
  batchesOf,
  uuid7,
  SendError,
  PIECE,
  BATCH_ACCOUNTS,
  MANIFEST,
};
