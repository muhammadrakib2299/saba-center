"use strict";
/**
 * Sealing an account's files before they leave this PC (D189, D223).
 *
 * The same format the hub's worker opens (`app/hub/sealing.py`):
 *
 *   bundle = "SBB1" | header length (uint32, big-endian) | header JSON
 *            {"v": 1, "files": [{"name", "size"}]} | the files' bytes, in that order
 *   sealed = "SBS1" | kid length (1 byte) | kid | ephemeral X25519 public key (32) | nonce (12)
 *            | AES-256-GCM(bundle, aad = everything before it) | tag (16)
 *   key    = HKDF-SHA256(X25519(ephemeral, intake), salt = ephemeral || intake,
 *            info = "saba-intake/1"), 32 bytes
 *
 * Only the hub's worker holds the intake private key: nothing between this PC and it -- not the
 * hub's door, not a proxy, not a certificate someone installed here -- can read what is sealed.
 */

const crypto = require("node:crypto");

const SEAL_MAGIC = Buffer.from("SBS1", "ascii");
const BUNDLE_MAGIC = Buffer.from("SBB1", "ascii");
const SEAL_INFO = Buffer.from("saba-intake/1", "ascii");
const MAX_BUNDLE_FILES = 8;

function bundle(files) {
  if (!Array.isArray(files) || files.length < 1 || files.length > MAX_BUNDLE_FILES) {
    throw new Error(`a bundle holds 1 to ${MAX_BUNDLE_FILES} files`);
  }
  const header = Buffer.from(
    JSON.stringify({ v: 1, files: files.map((file) => ({ name: file.name, size: file.data.length })) }),
    "utf8",
  );
  const length = Buffer.alloc(4);
  length.writeUInt32BE(header.length);
  return Buffer.concat([BUNDLE_MAGIC, length, header, ...files.map((file) => file.data)]);
}

function x25519Public(rawB64url) {
  return crypto.createPublicKey({ key: { kty: "OKP", crv: "X25519", x: rawB64url }, format: "jwk" });
}

function rawPublic(keyObject) {
  return Buffer.from(keyObject.export({ format: "jwk" }).x, "base64url");
}

function sealKey(shared, ephemeralRaw, recipientRaw) {
  return Buffer.from(
    crypto.hkdfSync("sha256", shared, Buffer.concat([ephemeralRaw, recipientRaw]), SEAL_INFO, 32),
  );
}

/** `plaintext` sealed to the intake key `recipientB64url` (raw X25519, base64url) named `kid`. */
function seal(plaintext, recipientB64url, kid) {
  const kidBytes = Buffer.from(kid, "ascii");
  if (kidBytes.length < 1 || kidBytes.length > 64) throw new Error("a key id is 1 to 64 characters");
  const recipient = x25519Public(recipientB64url);
  const recipientRaw = rawPublic(recipient);
  const ephemeral = crypto.generateKeyPairSync("x25519");
  const ephemeralRaw = rawPublic(ephemeral.publicKey);
  const shared = crypto.diffieHellman({ privateKey: ephemeral.privateKey, publicKey: recipient });
  const key = sealKey(shared, ephemeralRaw, recipientRaw);
  const nonce = crypto.randomBytes(12);
  const head = Buffer.concat([SEAL_MAGIC, Buffer.from([kidBytes.length]), kidBytes, ephemeralRaw, nonce]);
  const cipher = crypto.createCipheriv("aes-256-gcm", key, nonce);
  cipher.setAAD(head);
  return Buffer.concat([head, cipher.update(plaintext), cipher.final(), cipher.getAuthTag()]);
}

/** The bundle inside `sealed`, with the intake private key -- for the tests only: this app never
 *  holds one. */
function unsealForTests(sealed, privateKeyObject) {
  if (!sealed.subarray(0, 4).equals(SEAL_MAGIC)) throw new Error("not a sealed file");
  const kidLength = sealed[4];
  const offset = 5 + kidLength;
  const ephemeralRaw = sealed.subarray(offset, offset + 32);
  const nonce = sealed.subarray(offset + 32, offset + 44);
  const body = sealed.subarray(offset + 44, sealed.length - 16);
  const tag = sealed.subarray(sealed.length - 16);
  const ephemeral = x25519Public(ephemeralRaw.toString("base64url"));
  const shared = crypto.diffieHellman({ privateKey: privateKeyObject, publicKey: ephemeral });
  const recipientRaw = rawPublic(crypto.createPublicKey(privateKeyObject));
  const decipher = crypto.createDecipheriv("aes-256-gcm", sealKey(shared, ephemeralRaw, recipientRaw), nonce);
  decipher.setAAD(sealed.subarray(0, offset + 44));
  decipher.setAuthTag(tag);
  return Buffer.concat([decipher.update(body), decipher.final()]);
}

module.exports = { bundle, seal, unsealForTests, SEAL_MAGIC, BUNDLE_MAGIC, MAX_BUNDLE_FILES };
