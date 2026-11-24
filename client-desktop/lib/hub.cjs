"use strict";
/**
 * The hub, as this app calls it (H-20, D222): `https://hub.sabamobela.com/hub/v1/intake/...`,
 * every request with the access token and a fresh DPoP proof for its exact address.
 *
 * The intake key comes back **signed**; the signature is checked against the hub's signing key
 * built into this app before a single file is sealed to it (the spec's 6.2, step 2).
 */

const { Clock } = require("./clock.cjs");
const { dpopProof, verifyEd25519 } = require("./keys.cjs");

const INTAKE_KEY_CONTEXT = "saba-intake-key/1";

class HubError extends Error {
  constructor(message, { status = 0, code = "", details = {} } = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

class Hub {
  /**
   * `token({fresh})` gives an access token -- a new one when `fresh` -- from the session.
   * `signingKey` is the hub's Ed25519 signing key (raw, base64url), built into this app.
   */
  constructor({ base, privateKey, token, signingKey, version, clock = new Clock(), fetchImpl = globalThis.fetch }) {
    this.base = base.replace(/\/+$/, "");
    this.privateKey = privateKey;
    this.token = token;
    this.signingKey = signingKey;
    this.version = version;
    this.clock = clock;
    this.fetch = fetchImpl;
  }

  async call(method, path, { json = undefined, body = undefined, headers = {} } = {}, retried = false) {
    const accessToken = await this.token({ fresh: retried === "token" });
    const url = `${this.base}${path}`;
    const all = {
      Authorization: `DPoP ${accessToken}`,
      // The hub checks a proof against its own address and the path, never the query.
      DPoP: dpopProof({ privateKey: this.privateKey, htm: method, htu: url.split("?")[0], accessToken, offset: this.clock.offset }),
      "Saba-Client-Version": this.version,
      ...headers,
    };
    let payload = body;
    if (json !== undefined) {
      all["Content-Type"] = "application/json";
      payload = JSON.stringify(json);
    }
    let response;
    try {
      response = await this.fetch(url, { method, headers: all, body: payload, redirect: "error" });
    } catch {
      throw new HubError("The hub could not be reached. Check the internet; nothing is lost.", { code: "OFFLINE" });
    }
    const moved = this.clock.note(response);
    const text = await response.text();
    let answer = {};
    try {
      answer = text ? JSON.parse(text) : {};
    } catch {
      answer = {};
    }
    if (response.ok) return answer;
    if (response.status === 401 && !retried) {
      // The hub says no more than "sign in again" (RFC 9449 §7.1). Either the proof's time was
      // off -- and the clock has just been put right -- or the token ran out: one more try.
      return this.call(method, path, { json, body, headers }, Math.abs(moved) >= 2 ? "clock" : "token");
    }
    const error = answer.error || {};
    throw new HubError(error.message || `The hub answered ${response.status}.`, {
      status: response.status,
      code: error.code || "",
      details: error,
    });
  }

  /** The intake key, only once its signature is the hub's. */
  async intakeKey() {
    if (!this.signingKey) {
      throw new HubError(
        "This copy of Saba MoBeLa Desktop was built without the hub's key, so nothing can be sent. Install the copy from sabamobela.com.",
        { code: "NO_SIGNING_KEY" },
      );
    }
    const answer = await this.call("GET", "/hub/v1/intake/key");
    const kid = typeof answer.kid === "string" ? answer.kid : "";
    const publicKey = typeof answer.public_key === "string" ? answer.public_key : "";
    const signature = typeof answer.signature === "string" ? answer.signature : "";
    let good = false;
    try {
      good = Boolean(kid && publicKey && signature) && verifyEd25519(this.signingKey, [INTAKE_KEY_CONTEXT, kid, publicKey].join("\n"), signature);
    } catch {
      good = false;
    }
    if (!good) {
      throw new HubError("The hub's intake key is not signed by the hub. Nothing was sent: tell Saba MoBeLa.", {
        code: "UNSIGNED_KEY",
      });
    }
    return { kid, publicKey };
  }

  openBatch(batchId, files, note) {
    return this.call("POST", "/hub/v1/intake/batches", {
      json: { batch_id: batchId, files, ...(note ? { note } : {}) },
    });
  }

  putPiece(batchId, position, data, start, total) {
    const end = start + data.length - 1;
    return this.call("PUT", `/hub/v1/intake/batches/${batchId}/files/${position}`, {
      body: data,
      headers: { "Content-Range": `bytes ${start}-${end}/${total}`, "Content-Type": "application/octet-stream" },
    });
  }

  where(batchId, position) {
    return this.call("GET", `/hub/v1/intake/batches/${batchId}/files/${position}`);
  }

  commit(batchId) {
    return this.call("POST", `/hub/v1/intake/batches/${batchId}/commit`);
  }

  abandon(batchId) {
    return this.call("POST", `/hub/v1/intake/batches/${batchId}/abandon`);
  }

  batch(batchId) {
    return this.call("GET", `/hub/v1/intake/batches/${batchId}`);
  }

  async batches(limit = 30) {
    const answer = await this.call("GET", `/hub/v1/intake/batches?limit=${Math.max(1, Math.min(100, limit))}`);
    return Array.isArray(answer.batches) ? answer.batches : [];
  }
}

module.exports = { Hub, HubError, INTAKE_KEY_CONTEXT };
