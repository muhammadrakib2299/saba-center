"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const { dpopProof, fromPem, newKey, pkce, publicJwk, thumbprint, toPem, verifyEd25519 } = require("../lib/keys.cjs");
const { VECTORS } = require("./helpers.cjs");

test("the thumbprint is RFC 8037's own example (A.3)", () => {
  const jwk = { kty: "OKP", crv: "Ed25519", x: "11qYAYKxCrfVS_7TyWQHOg7hcvPapiMlrwIaaPcHURo" };
  assert.equal(thumbprint(jwk), "kPrK_qmxVWaYVA9wwBF6Iuo3vVzz7TxHCTwXBygrS4k");
});

test("a proof is signed by this installation's key, for one method and address, bound to the token", () => {
  const key = newKey();
  const htu = "https://hub.sabamobela.com/hub/v1/intake/batches/b/files/0";
  const proof = dpopProof({ privateKey: key, htm: "PUT", htu, accessToken: "token-1", offset: 120 });
  const [h, p, s] = proof.split(".");
  const header = JSON.parse(Buffer.from(h, "base64url"));
  const claims = JSON.parse(Buffer.from(p, "base64url"));

  assert.deepEqual(header, { typ: "dpop+jwt", alg: "EdDSA", jwk: publicJwk(key) });
  assert.equal(claims.htm, "PUT");
  assert.equal(claims.htu, htu);
  assert.equal(claims.ath, crypto.createHash("sha256").update("token-1").digest("base64url"));
  assert.ok(Math.abs(claims.iat - (Date.now() / 1000 + 120)) < 5, "dated by the server's clock");
  assert.ok(claims.jti.length >= 22);
  assert.ok(crypto.verify(null, Buffer.from(`${h}.${p}`), crypto.createPublicKey(key), Buffer.from(s, "base64url")));
});

test("a proof without a token carries no ath, and each proof has its own jti", () => {
  const key = newKey();
  const one = JSON.parse(Buffer.from(dpopProof({ privateKey: key, htm: "POST", htu: "https://x/a" }).split(".")[1], "base64url"));
  const two = JSON.parse(Buffer.from(dpopProof({ privateKey: key, htm: "POST", htu: "https://x/a" }).split(".")[1], "base64url"));
  assert.equal(one.ath, undefined);
  assert.notEqual(one.jti, two.jti);
});

test("PKCE: a verifier, its S256 challenge, and a state of the shapes the gateway takes", () => {
  for (let i = 0; i < 20; i += 1) {
    const { verifier, challenge, state } = pkce();
    assert.match(verifier, /^[A-Za-z0-9._~-]{43,128}$/);
    assert.match(challenge, /^[A-Za-z0-9_-]{43}$/);
    assert.match(state, /^[A-Za-z0-9_-]{43,128}$/);
    assert.equal(challenge, crypto.createHash("sha256").update(verifier).digest("base64url"));
  }
});

test("the key is kept and comes back the same; another kind of key is refused", () => {
  const key = newKey();
  assert.equal(thumbprint(publicJwk(fromPem(toPem(key)))), thumbprint(publicJwk(key)));
  const rsa = crypto.generateKeyPairSync("rsa", { modulusLength: 2048 }).privateKey;
  assert.throws(() => fromPem(rsa.export({ format: "pem", type: "pkcs8" })), /Ed25519/);
});

test("the hub's signature over its intake key verifies with the hub's key, and with no other", () => {
  const signed = VECTORS.signed_intake_key;
  const message = ["saba-intake-key/1", signed.kid, signed.public_key].join("\n");
  assert.ok(verifyEd25519(VECTORS.signing_public_key, message, signed.signature));
  const other = publicJwk(newKey()).x;
  assert.equal(verifyEd25519(other, message, signed.signature), false);
  assert.equal(verifyEd25519(VECTORS.signing_public_key, `${message}x`, signed.signature), false);
});
