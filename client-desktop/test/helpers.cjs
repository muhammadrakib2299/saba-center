"use strict";
/**
 * Stand-ins for the hub and the website's gateway, on 127.0.0.1, close enough to the real ones
 * (`app/hub/intake.py`, the website's `center/routes.py`) that the app's code is tested as it
 * runs: real HTTP, real DPoP proofs checked, real sealed files opened.
 */

const crypto = require("node:crypto");
const fs = require("node:fs");
const fsp = require("node:fs/promises");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");

const VECTORS = JSON.parse(
  fs.readFileSync(path.join(__dirname, "..", "..", "tests", "fixtures", "client_app", "vectors.json"), "utf8"),
);

function intakePrivateKey() {
  return crypto.createPrivateKey({
    key: { kty: "OKP", crv: "X25519", d: VECTORS.intake_private_key, x: VECTORS.intake_public_key },
    format: "jwk",
  });
}

function unbundle(data) {
  assert(data.subarray(0, 4).toString("ascii") === "SBB1", "not a bundle");
  const length = data.readUInt32BE(4);
  const header = JSON.parse(data.subarray(8, 8 + length).toString("utf8"));
  let at = 8 + length;
  return header.files.map((file) => {
    const part = data.subarray(at, at + file.size);
    at += file.size;
    return { name: file.name, data: part };
  });
}

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

async function tempFolder(name = "saba-desktop-") {
  return fsp.mkdtemp(path.join(os.tmpdir(), name));
}

const SQLITE = Buffer.from("SQLite format 3\u0000", "latin1");

/** A session file: SQLite's header, then `size` bytes in all. */
function sessionBytes(size = 2048, seed = 1) {
  const body = crypto.createHash("sha256").update(String(seed)).digest();
  const out = Buffer.alloc(Math.max(size, SQLITE.length));
  SQLITE.copy(out, 0);
  for (let i = SQLITE.length; i < out.length; i += 1) out[i] = body[i % body.length];
  return out;
}

async function readBody(request) {
  const chunks = [];
  for await (const chunk of request) chunks.push(chunk);
  return Buffer.concat(chunks);
}

function json(response, status, body, headers = {}) {
  response.writeHead(status, { "Content-Type": "application/json", ...headers });
  response.end(JSON.stringify(body));
}

/** A DPoP proof checked as the hub and the gateway check one; returns its claims or throws. */
function checkProof(proof, { method, url, accessToken = null, seen }) {
  const [h, p, s] = String(proof || "").split(".");
  const header = JSON.parse(Buffer.from(h, "base64url"));
  const claims = JSON.parse(Buffer.from(p, "base64url"));
  assert(header.typ === "dpop+jwt" && header.alg === "EdDSA", "not a DPoP proof");
  const key = crypto.createPublicKey({ key: header.jwk, format: "jwk" });
  assert(crypto.verify(null, Buffer.from(`${h}.${p}`, "ascii"), key, Buffer.from(s, "base64url")), "bad signature");
  assert(claims.htm === method, `htm ${claims.htm} is not ${method}`);
  assert(claims.htu === url, `htu ${claims.htu} is not ${url}`);
  assert(!seen.has(claims.jti), "a proof used twice");
  seen.add(claims.jti);
  if (accessToken) {
    const ath = crypto.createHash("sha256").update(accessToken, "ascii").digest("base64url");
    assert(claims.ath === ath, "the proof is not bound to the token");
  }
  return { header, claims };
}

/**
 * The hub's intake. `tokens` are the access tokens it takes; `failPutsAfter` makes it answer
 * 503 to every PUT after that many (a dropped connection); `signed` is the signed key it hands out.
 */
async function fakeHub({ tokens = new Set(["access-1"]), signed = VECTORS.signed_intake_key } = {}) {
  const hub = {
    batches: new Map(),
    seen: new Set(),
    tokens,
    failPutsAfter: Infinity,
    puts: 0,
    bytesIn: 0,
    calls: [],
    proofs: [],
    base: "",
  };
  const status = (batch) => {
    const files = { pending: 0, received: 0, accepted: 0, duplicate: 0, rejected: 0, quarantined: 0 };
    for (const file of batch.files) files[file.state] += 1;
    return {
      batch_id: batch.id,
      state: batch.state,
      note: batch.note,
      file_count: batch.files.length,
      total_bytes: batch.files.reduce((sum, file) => sum + file.size, 0),
      files,
      accounts: { accepted: 0, duplicate: 0, rejected: 0, quarantined: 0 },
      problems: [],
      created_at: batch.created,
      committed_at: batch.committed || null,
      finished_at: null,
      error: null,
    };
  };
  const fileState = (file, position) => ({
    position,
    size: file.size,
    received: file.state === "pending" ? file.received : file.size,
    state: file.state,
    reason: null,
  });
  const server = http.createServer(async (request, response) => {
    const url = new URL(request.url, "http://127.0.0.1");
    const body = await readBody(request);
    hub.calls.push(`${request.method} ${url.pathname}`);
    const [scheme, token] = String(request.headers.authorization || "").split(" ");
    try {
      assert(scheme === "DPoP" && hub.tokens.has(token), "token");
      const { claims } = checkProof(request.headers.dpop, {
        method: request.method,
        url: hub.base + url.pathname,
        accessToken: token,
        seen: hub.seen,
      });
      hub.proofs.push(claims);
    } catch {
      return json(response, 401, { error: { code: "UNAUTHORIZED", message: "Sign in again." } }, { "WWW-Authenticate": "DPoP" });
    }
    const parts = url.pathname.split("/").filter(Boolean); // hub v1 intake ...
    if (parts.slice(0, 3).join("/") !== "hub/v1/intake") return json(response, 404, {});
    const rest = parts.slice(3);
    const refuse = (status, code, message, details = {}) => json(response, status, { error: { code, message, ...details } });
    if (request.method === "GET" && rest[0] === "key") return json(response, 200, signed);
    if (request.method === "POST" && rest.length === 1 && rest[0] === "batches") {
      const input = JSON.parse(body.toString("utf8"));
      const fingerprint = JSON.stringify(input.files.map((file) => [file.name, file.size, file.sha256]));
      const existing = hub.batches.get(input.batch_id);
      if (existing) {
        if (existing.fingerprint !== fingerprint) return refuse(409, "CONFLICT", "That batch id was used for another delivery.");
        return json(response, 200, status(existing));
      }
      const batch = {
        id: input.batch_id,
        note: input.note || null,
        fingerprint,
        state: "open",
        created: new Date().toISOString(),
        files: input.files.map((file) => ({ ...file, received: 0, state: "pending", data: Buffer.alloc(0) })),
      };
      hub.batches.set(batch.id, batch);
      return json(response, 201, status(batch));
    }
    if (request.method === "GET" && rest.length === 1 && rest[0] === "batches") {
      return json(response, 200, { batches: [...hub.batches.values()].reverse().map(status) });
    }
    const batch = hub.batches.get(rest[1]);
    if (!batch) return refuse(404, "NOT_FOUND", "There is no such batch.");
    if (rest.length === 2 && request.method === "GET") return json(response, 200, status(batch));
    if (rest[2] === "commit") {
      if (batch.state !== "open") return json(response, 200, status(batch));
      if (batch.files.some((file) => file.state === "pending")) return refuse(409, "INCOMPLETE", "Not all arrived.");
      batch.state = "received";
      batch.committed = new Date().toISOString();
      return json(response, 200, status(batch));
    }
    if (rest[2] === "abandon") {
      if (batch.state !== "open") return refuse(409, "NOT_OPEN", "Only an open batch can be let go.");
      batch.state = "failed";
      return json(response, 200, status(batch));
    }
    if (rest[2] === "files") {
      const position = Number(rest[3]);
      const file = batch.files[position];
      if (!file) return refuse(404, "NOT_FOUND", "There is no such file in this batch.");
      if (request.method === "GET") return json(response, 200, fileState(file, position));
      hub.puts += 1;
      if (hub.puts > hub.failPutsAfter) return refuse(503, "UNAVAILABLE", "The hub cannot take files now.");
      if (batch.state !== "open") return refuse(409, "NOT_OPEN", "This batch is committed.");
      const match = /^bytes (\d+)-(\d+)\/(\d+)$/.exec(String(request.headers["content-range"] || ""));
      if (!match) return refuse(400, "BAD_RANGE", "Content-Range.");
      const [start, end, total] = match.slice(1).map(Number);
      if (end - start + 1 !== body.length || total !== file.size) return refuse(400, "BAD_RANGE", "mismatch");
      if (file.state !== "pending" || end < file.received) return json(response, 200, fileState(file, position));
      if (start !== file.received) {
        return refuse(409, "OUT_OF_ORDER", `The hub has ${file.received} bytes.`, { received: file.received });
      }
      file.data = Buffer.concat([file.data.subarray(0, start), body]);
      file.received = start + body.length;
      hub.bytesIn += body.length;
      if (file.received === file.size) {
        if (crypto.createHash("sha256").update(file.data).digest("hex") !== file.sha256) {
          file.received = 0;
          file.data = Buffer.alloc(0);
          return refuse(422, "CHECKSUM", "The file did not match its SHA-256.", { received: 0 });
        }
        file.state = "received";
      }
      return json(response, 200, fileState(file, position));
    }
    return json(response, 404, {});
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  hub.base = `http://127.0.0.1:${server.address().port}`;
  hub.close = () => new Promise((resolve) => server.close(resolve));
  return hub;
}

/** The website's gateway: `/device/token`, `/token/refresh` and `/sign-out`, with proofs checked. */
async function fakeGateway({ clockAhead = 0, refuseFirstProof = false } = {}) {
  const gateway = { seen: new Set(), calls: [], proofs: [], issued: 0, refreshTokens: new Set(), base: "", origin: "" };
  let refusedOnce = false;
  const server = http.createServer(async (request, response) => {
    const url = new URL(request.url, "http://127.0.0.1");
    const body = JSON.parse((await readBody(request)).toString("utf8") || "{}");
    gateway.calls.push({ method: request.method, path: url.pathname, query: url.search, body });
    const date = new Date(Date.now() + clockAhead * 1000).toUTCString();
    let claims;
    try {
      const [, token] = String(request.headers.authorization || "").split(" ");
      ({ claims } = checkProof(request.headers.dpop, {
        method: request.method,
        url: gateway.origin + url.pathname,
        accessToken: token || null,
        seen: gateway.seen,
      }));
      gateway.proofs.push(claims);
    } catch {
      return json(response, 401, { error: { code: "INVALID_TOKEN", message: "The credential is not valid." } }, { Date: date });
    }
    if (refuseFirstProof && !refusedOnce) {
      refusedOnce = true;
      return json(response, 401, { error: { code: "INVALID_TOKEN", message: "The credential is not valid." } }, { Date: date });
    }
    const issue = () => {
      gateway.issued += 1;
      const refresh = `refresh-${gateway.issued}`;
      gateway.refreshTokens.add(refresh);
      return { access_token: `access-${gateway.issued}`, refresh_token: refresh, token_type: "Bearer", expires_in: 900 };
    };
    if (url.pathname.endsWith("/device/token")) {
      return json(response, 200, { ...issue(), member: { email: "client@example.test", display_name: "A Client" }, project: { key: "saba_mobela", name: "Saba MoBeLa" } }, { Date: date });
    }
    if (url.pathname.endsWith("/token/refresh")) {
      if (!gateway.refreshTokens.delete(body.refresh_token)) {
        return json(response, 401, { error: { code: "INVALID_TOKEN", message: "The credential is not valid." } }, { Date: date });
      }
      return json(response, 200, issue(), { Date: date });
    }
    if (url.pathname.endsWith("/sign-out")) {
      response.writeHead(204, { Date: date }).end();
      return undefined;
    }
    return json(response, 404, {});
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  gateway.origin = `http://127.0.0.1:${server.address().port}`;
  gateway.base = `${gateway.origin}/api/v1/center`;
  gateway.close = () => new Promise((resolve) => server.close(resolve));
  return gateway;
}

module.exports = { VECTORS, intakePrivateKey, unbundle, tempFolder, sessionBytes, fakeHub, fakeGateway, checkProof, SQLITE };
