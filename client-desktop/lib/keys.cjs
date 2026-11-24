"use strict";
/**
 * This installation's own key, and the proofs it signs (D186, RFC 9449).
 *
 * The key is Ed25519, made on this PC the first time the app starts and never sent anywhere:
 * the website binds every token to its thumbprint (`cnf.jkt`, RFC 7638), and every call carries
 * a DPoP proof signed with it, so a token copied off this PC is useless anywhere else.
 *
 * Pure: Node's own crypto, no file, no network. `store.cjs` keeps the key; `main.cjs` asks.
 */

const crypto = require("node:crypto");

function b64url(data) {
  return Buffer.from(data).toString("base64url");
}

function newKey() {
  return crypto.generateKeyPairSync("ed25519").privateKey;
}

function fromPem(pem) {
  const key = crypto.createPrivateKey(pem);
  if (key.asymmetricKeyType !== "ed25519") throw new Error("not an Ed25519 key");
  return key;
}

function toPem(privateKey) {
  return privateKey.export({ format: "pem", type: "pkcs8" }).toString();
}

/** The key's public half as a JWK, with exactly the members RFC 8037 gives an OKP key. */
function publicJwk(privateKey) {
  const jwk = crypto.createPublicKey(privateKey).export({ format: "jwk" });
  return { kty: "OKP", crv: "Ed25519", x: jwk.x };
}

/** RFC 7638: SHA-256 over the required members, in lexicographic order, no whitespace. */
function thumbprint(jwk) {
  const canonical = JSON.stringify({ crv: jwk.crv, kty: jwk.kty, x: jwk.x });
  return b64url(crypto.createHash("sha256").update(canonical).digest());
}

function sign(header, payload, privateKey) {
  const input = `${b64url(JSON.stringify(header))}.${b64url(JSON.stringify(payload))}`;
  const signature = crypto.sign(null, Buffer.from(input, "ascii"), privateKey);
  return `${input}.${b64url(signature)}`;
}

/**
 * One DPoP proof for a request of `htm` to exactly `htu`. With an access token, `ath` binds the
 * proof to it. `offset` is the seconds this PC's clock is behind the server's (D218): the proof's
 * `iat` is the server's time, or a PC whose clock runs fast is refused.
 */
function dpopProof({ privateKey, htm, htu, accessToken = null, offset = 0 }) {
  const payload = {
    htm,
    htu,
    iat: Math.floor(Date.now() / 1000 + offset),
    jti: b64url(crypto.randomBytes(18)),
  };
  if (accessToken) {
    payload.ath = b64url(crypto.createHash("sha256").update(accessToken, "ascii").digest());
  }
  return sign({ typ: "dpop+jwt", alg: "EdDSA", jwk: publicJwk(privateKey) }, payload, privateKey);
}

/** A PKCE pair (RFC 7636, S256), and a state for the round trip. */
function pkce() {
  const verifier = b64url(crypto.randomBytes(48));
  const challenge = b64url(crypto.createHash("sha256").update(verifier, "ascii").digest());
  // The gateway takes a state of 43 to 128 characters: 32 random bytes are 43.
  return { verifier, challenge, state: b64url(crypto.randomBytes(32)) };
}

/** Whether a signature over `message` is the hub's signing key's (the intake key, D223). */
function verifyEd25519(publicRawB64url, message, signatureB64url) {
  const key = crypto.createPublicKey({
    key: { kty: "OKP", crv: "Ed25519", x: publicRawB64url },
    format: "jwk",
  });
  return crypto.verify(null, Buffer.from(message), key, Buffer.from(signatureB64url, "base64url"));
}

module.exports = { b64url, newKey, fromPem, toPem, publicJwk, thumbprint, sign, dpopProof, pkce, verifyEd25519 };
