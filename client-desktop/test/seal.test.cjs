"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const { bundle, seal, unsealForTests } = require("../lib/seal.cjs");
const { VECTORS, intakePrivateKey, unbundle } = require("./helpers.cjs");

test("a file the hub sealed (Python) opens here: one format on both sides", () => {
  const files = unbundle(unsealForTests(Buffer.from(VECTORS.python_sealed, "base64"), intakePrivateKey()));
  assert.deepEqual(
    files.map((file) => [file.name, file.data.length, crypto.createHash("sha256").update(file.data).digest("hex")]),
    VECTORS.files.map((file) => [file.name, file.size, file.sha256]),
  );
});

test("the bundle is exactly what the worker reads", () => {
  const data = bundle([
    { name: "1.session", data: Buffer.from("ab") },
    { name: "1.json", data: Buffer.from("{}") },
  ]);
  const header = '{"v":1,"files":[{"name":"1.session","size":2},{"name":"1.json","size":2}]}';
  const length = Buffer.alloc(4);
  length.writeUInt32BE(header.length);
  assert.deepEqual(data, Buffer.concat([Buffer.from("SBB1"), length, Buffer.from(header), Buffer.from("ab{}")]));
  assert.throws(() => bundle([]));
  assert.throws(() => bundle(Array.from({ length: 9 }, (_, i) => ({ name: `${i}`, data: Buffer.alloc(1) }))));
});

test("sealed to the intake key: the header names the key; changed by a byte, it does not open", () => {
  const plain = bundle([{ name: "905370000001.session", data: crypto.randomBytes(5000) }]);
  const sealed = seal(plain, VECTORS.intake_public_key, VECTORS.intake_kid);
  assert.equal(sealed.subarray(0, 4).toString("ascii"), "SBS1");
  assert.equal(sealed[4], 2);
  assert.equal(sealed.subarray(5, 7).toString("ascii"), "t1");
  assert.deepEqual(unsealForTests(sealed, intakePrivateKey()), plain);
  for (const at of [5, 10, 50, sealed.length - 1]) {
    const changed = Buffer.from(sealed);
    changed[at] ^= 1;
    assert.throws(() => unsealForTests(changed, intakePrivateKey()));
  }
});

test("each seal is new: the same files never seal to the same bytes", () => {
  const plain = bundle([{ name: "a", data: Buffer.from("same") }]);
  assert.notDeepEqual(seal(plain, VECTORS.intake_public_key, "t1"), seal(plain, VECTORS.intake_public_key, "t1"));
});

test("a key that is not a key is refused before anything is sealed", () => {
  assert.throws(() => seal(Buffer.from("x"), "not-a-key", "t1"));
  assert.throws(() => seal(Buffer.from("x"), VECTORS.intake_public_key, ""));
});
