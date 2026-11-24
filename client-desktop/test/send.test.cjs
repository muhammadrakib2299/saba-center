"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs/promises");
const path = require("node:path");
const { Hub, HubError } = require("../lib/hub.cjs");
const { newKey } = require("../lib/keys.cjs");
const { scan } = require("../lib/scan.cjs");
const { unsealForTests } = require("../lib/seal.cjs");
const { batchesOf, deliver, deliverWaiting, discard, phonesOf, sendAccounts, waiting, PIECE } = require("../lib/send.cjs");
const { VECTORS, fakeHub, intakePrivateKey, sessionBytes, tempFolder, unbundle } = require("./helpers.cjs");

async function accountsFolder(sizes) {
  const folder = await tempFolder();
  for (const [index, size] of sizes.entries()) {
    const phone = `90537000${String(index).padStart(4, "0")}`;
    await fs.writeFile(path.join(folder, `${phone}.session`), sessionBytes(size, index));
    await fs.writeFile(path.join(folder, `${phone}.json`), JSON.stringify({ phone }));
  }
  return folder;
}

function hubFor(server, { signingKey = VECTORS.signing_public_key, token } = {}) {
  return new Hub({
    base: server.base,
    privateKey: newKey(),
    token: token || (async () => "access-1"),
    signingKey,
    version: "0.1.0",
  });
}

function opened(file) {
  return unbundle(unsealForTests(file.data, intakePrivateKey()));
}

test("a folder's accounts reach the hub sealed: names without numbers, contents only the hub can open", async () => {
  const server = await fakeHub();
  try {
    const folder = await accountsFolder([3000, 5000, 7000]);
    const { accounts } = await scan(folder);
    const outbox = path.join(await tempFolder(), "outbox");
    const sentDir = path.join(path.dirname(outbox), "sent");
    const results = await sendAccounts({ hub: hubFor(server), accounts, outbox, note: "first\nbatch", sentDir });

    assert.equal(results.length, 1);
    assert.equal(results[0].state, "received");
    const batch = server.batches.get(results[0].batch_id);
    assert.equal(batch.note, "first batch", "a note is one line");
    assert.deepEqual(batch.files.map((file) => file.name), ["f00000.sealed", "f00001.sealed", "f00002.sealed"]);
    for (const [index, file] of batch.files.entries()) {
      assert.ok(!file.data.includes(Buffer.from("SQLite format 3")), "nothing readable travels");
      const parts = opened(file);
      const account = accounts[index];
      assert.deepEqual(parts.map((part) => part.name), account.files.map((entry) => entry.name));
      for (const [at, part] of parts.entries()) {
        assert.deepEqual(part.data, await fs.readFile(account.files[at].path));
      }
    }
    assert.deepEqual(await waiting(outbox), [], "the outbox is empty once the hub has everything");
    assert.deepEqual(await phonesOf(sentDir, results[0].batch_id), accounts.map((account) => account.phone));
    assert.ok(server.proofs.every((claims) => claims.ath), "every call proves the key its token is bound to");
  } finally {
    await server.close();
  }
});

test("a large file goes up in pieces", async () => {
  const server = await fakeHub();
  try {
    const folder = await accountsFolder([PIECE * 2 + 1234]);
    const { accounts } = await scan(folder);
    const outbox = path.join(await tempFolder(), "outbox");
    await sendAccounts({ hub: hubFor(server), accounts, outbox });
    assert.equal(server.puts, 3);
    const [batch] = server.batches.values();
    assert.equal(opened(batch.files[0])[0].data.length, PIECE * 2 + 1234);
  } finally {
    await server.close();
  }
});

test("a sending that stops is finished later, and nothing the hub has is sent twice", async () => {
  const server = await fakeHub();
  try {
    const folder = await accountsFolder([PIECE + 500, 4000, 4000, PIECE + 700]);
    const { accounts } = await scan(folder);
    const outbox = path.join(await tempFolder(), "outbox");
    const hub = hubFor(server);
    server.failPutsAfter = 3; // the connection drops in the middle of the third file

    await assert.rejects(sendAccounts({ hub, accounts, outbox }), (error) => error instanceof HubError && error.status === 503);
    const queued = await waiting(outbox);
    assert.equal(queued.length, 1, "the batch waits on this PC, sealed");
    assert.equal(queued[0].accounts, 4);

    server.failPutsAfter = Infinity;
    const before = server.bytesIn;
    const [status] = await deliverWaiting(hub, outbox);
    assert.equal(status.state, "received");
    const [batch] = server.batches.values();
    const total = batch.files.reduce((sum, file) => sum + file.size, 0);
    assert.equal(server.bytesIn, total, "every byte arrived exactly once");
    assert.ok(server.bytesIn > before);
    assert.ok(server.calls.some((call) => call.startsWith("GET /hub/v1/intake/batches/")), "asked where the hub got to");
    assert.deepEqual(await waiting(outbox), []);
  } finally {
    await server.close();
  }
});

test("a batch the hub already has is only tidied away", async () => {
  const server = await fakeHub();
  try {
    const folder = await accountsFolder([2000]);
    const { accounts } = await scan(folder);
    const outbox = path.join(await tempFolder(), "outbox");
    const hub = hubFor(server);
    await sendAccounts({ hub, accounts, outbox });
    // As if the app had stopped after the commit and before deleting its copy:
    const [batch] = server.batches.values();
    const copy = path.join(outbox, batch.id);
    await fs.mkdir(copy, { recursive: true });
    await fs.writeFile(
      path.join(copy, "manifest.json"),
      JSON.stringify({ v: 1, batch_id: batch.id, note: null, accounts: 1, files: batch.files.map(({ name, size, sha256 }) => ({ name, size, sha256 })) }),
    );
    const puts = server.puts;
    const status = await deliver(hub, copy);
    assert.equal(status.state, "received");
    assert.equal(server.puts, puts, "nothing sent again");
    assert.deepEqual(await waiting(outbox), []);
  } finally {
    await server.close();
  }
});

test("an intake key the hub did not sign is never sealed to", async () => {
  const forged = { ...VECTORS.signed_intake_key, public_key: VECTORS.signing_public_key };
  const server = await fakeHub({ signed: forged });
  try {
    const folder = await accountsFolder([2000]);
    const { accounts } = await scan(folder);
    const outbox = path.join(await tempFolder(), "outbox");
    await assert.rejects(sendAccounts({ hub: hubFor(server), accounts, outbox }), (error) => error.code === "UNSIGNED_KEY");
    assert.deepEqual(await waiting(outbox), []);
    assert.equal(server.batches.size, 0);
  } finally {
    await server.close();
  }
});

test("a copy built without the hub's key sends nothing", async () => {
  const server = await fakeHub();
  try {
    await assert.rejects(hubFor(server, { signingKey: "" }).intakeKey(), (error) => error.code === "NO_SIGNING_KEY");
    assert.equal(server.calls.length, 0);
  } finally {
    await server.close();
  }
});

test("a token that ran out is refreshed once, and the call goes through", async () => {
  const server = await fakeHub({ tokens: new Set(["access-2"]) });
  try {
    const asked = [];
    const hub = hubFor(server, {
      token: async ({ fresh } = {}) => {
        asked.push(Boolean(fresh));
        return fresh ? "access-2" : "access-1";
      },
    });
    const key = await hub.intakeKey();
    assert.equal(key.kid, "t1");
    assert.deepEqual(asked, [false, true]);
  } finally {
    await server.close();
  }
});

test("a waiting batch can be let go: the hub is told, the copy deleted", async () => {
  const server = await fakeHub();
  try {
    const folder = await accountsFolder([2000, 2000]);
    const { accounts } = await scan(folder);
    const outbox = path.join(await tempFolder(), "outbox");
    const hub = hubFor(server);
    server.failPutsAfter = 1;
    await assert.rejects(sendAccounts({ hub, accounts, outbox }));
    const [queued] = await waiting(outbox);
    await discard(hub, outbox, queued.batchId);
    assert.equal(server.batches.get(queued.batchId).state, "failed");
    assert.deepEqual(await waiting(outbox), []);
    await assert.rejects(discard(hub, outbox, "../../etc"), /no such batch/);
  } finally {
    await server.close();
  }
});

test("half a batch (a seal that did not finish) is thrown away, not sent", async () => {
  const outbox = path.join(await tempFolder(), "outbox");
  const half = path.join(outbox, "0190f5a2-1b2c-7d3e-8f40-123456789abc");
  await fs.mkdir(half, { recursive: true });
  await fs.writeFile(path.join(half, "f00000.sealed"), crypto.randomBytes(100));
  assert.deepEqual(await waiting(outbox), []);
  await assert.rejects(fs.stat(half));
});

test("batches stay inside the hub's limits", () => {
  const account = (size) => ({ phone: "1", files: [{ size }] });
  assert.deepEqual(batchesOf(Array.from({ length: 5 }, () => account(10)), { most: 2 }).map((batch) => batch.length), [2, 2, 1]);
  assert.deepEqual(batchesOf([account(600), account(600), account(10)], { bytes: 2500 }).map((batch) => batch.length), [2, 1]);
  assert.deepEqual(batchesOf([]), []);
});
