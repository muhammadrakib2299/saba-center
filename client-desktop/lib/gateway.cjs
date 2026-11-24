"use strict";
/**
 * Signing in through the person's own browser (D185, RFC 8252) at the website's gateway.
 *
 * The browser is sent to the gateway's `device/authorize` with a PKCE challenge, a state, this
 * installation's key thumbprint and a loopback address; the person signs in *there*, on
 * sabamobela.com, and approves this computer; the browser is sent back to the loopback address
 * with a code; this app spends the code once, with the PKCE verifier and a DPoP proof, for
 * tokens bound to its key. This app never sees a password.
 */

const http = require("node:http");
const { Clock } = require("./clock.cjs");
const { dpopProof, pkce, publicJwk, thumbprint } = require("./keys.cjs");

class GatewayError extends Error {
  constructor(message, { status = 0, code = "" } = {}) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

/** The platform as the gateway names one: lower case, letters, digits and `_`. */
function platformName() {
  if (process.platform === "win32") return "windows";
  if (process.platform === "darwin") return "macos";
  return process.platform.toLowerCase().replace(/[^a-z0-9_]/g, "") || "unknown";
}

class Gateway {
  constructor({ base, project, privateKey, version, deviceName = null, clock = new Clock(), fetchImpl = globalThis.fetch }) {
    this.base = base.replace(/\/+$/, "");
    this.project = project;
    this.privateKey = privateKey;
    this.version = version;
    this.deviceName = deviceName ? String(deviceName).slice(0, 120) : null;
    this.clock = clock;
    this.fetch = fetchImpl;
  }

  device() {
    const device = {
      platform: platformName(),
      architecture: process.arch.toLowerCase().replace(/[^a-z0-9_]/g, "") || "unknown",
      version: this.version,
    };
    if (this.deviceName) device.name = this.deviceName;
    return device;
  }

  authorizeUrl({ state, challenge, redirectUri }) {
    const query = new URLSearchParams({
      project: this.project,
      state,
      code_challenge: challenge,
      dpop_jkt: thumbprint(publicJwk(this.privateKey)),
      redirect_uri: redirectUri,
      platform: platformName(),
      client_version: this.version,
    });
    if (this.deviceName) query.set("device_name", this.deviceName);
    return `${this.base}/device/authorize?${query}`;
  }

  async post(path, body, { accessToken = null, retried = false } = {}) {
    const url = `${this.base}${path}`;
    const headers = {
      "Content-Type": "application/json",
      // A proof names the address without its query (RFC 9449 §4.2).
      DPoP: dpopProof({ privateKey: this.privateKey, htm: "POST", htu: url.split("?")[0], accessToken, offset: this.clock.offset }),
    };
    if (accessToken) headers.Authorization = `DPoP ${accessToken}`;
    let response;
    try {
      response = await this.fetch(url, { method: "POST", headers, body: JSON.stringify(body), redirect: "error" });
    } catch {
      throw new GatewayError("sabamobela.com could not be reached. Check the internet and try again.");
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
    const error = answer.error || {};
    // A proof refused while this PC's clock was learned to be off: once more, with the right time.
    if (!retried && response.status === 401 && Math.abs(moved) >= 2) {
      return this.post(path, body, { accessToken, retried: true });
    }
    throw new GatewayError(error.message || `sabamobela.com answered ${response.status}.`, {
      status: response.status,
      code: error.code || "",
    });
  }

  /** The code spent once, for tokens bound to this installation's key, and who signed in. */
  token({ code, verifier, redirectUri }) {
    return this.post("/device/token", {
      project: this.project,
      code,
      code_verifier: verifier,
      redirect_uri: redirectUri,
      device: this.device(),
    });
  }

  /** New tokens for a refresh token; the refresh token is spent (rotated). */
  refresh(refreshToken) {
    return this.post("/token/refresh", { project: this.project, refresh_token: refreshToken });
  }

  async signOut(accessToken) {
    try {
      await this.post(`/sign-out?project=${encodeURIComponent(this.project)}`, {}, { accessToken });
    } catch {
      // Forgotten here either way; the website's session ends on its own when it is not used.
    }
  }
}

const PAGE = (words) => `<!doctype html><meta charset="utf-8"><title>Saba MoBeLa Desktop</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{font-family:system-ui,sans-serif;display:grid;place-items:center;min-height:100vh;margin:0;
background:#f6f7f9;color:#1d2433}p{font-size:18px;max-width:30rem;text-align:center;padding:0 16px}
@media (prefers-color-scheme:dark){body{background:#12151c;color:#e6e9ef}}</style><p>${words}</p>`;
const DONE_PAGE = PAGE("Signed in. You can close this tab and go back to Saba MoBeLa Desktop.");
const FAILED_PAGE = PAGE("The sign-in did not finish. Go back to Saba MoBeLa Desktop and try again.");

/**
 * A loopback address that takes exactly one answer from the browser: `{redirectUri, wait()}`.
 * `wait()` resolves with the code once its state matches, or rejects on an error, a wrong state,
 * or after `timeoutMs`. The listener is closed either way.
 */
async function loopback({ state, timeoutMs = 5 * 60 * 1000 }) {
  let settle;
  let settled = false;
  const result = new Promise((resolve, reject) => {
    settle = {
      resolve: (value) => {
        if (!settled) {
          settled = true;
          resolve(value);
        }
      },
      reject: (error) => {
        if (!settled) {
          settled = true;
          reject(error);
        }
      },
    };
  });
  const server = http.createServer((request, response) => {
    const url = new URL(request.url, "http://127.0.0.1");
    if (request.method !== "GET" || url.pathname !== "/callback" || settled) {
      response.writeHead(404, { "Content-Type": "text/plain" }).end();
      return;
    }
    const code = url.searchParams.get("code");
    const good = url.searchParams.get("state") === state && Boolean(code);
    response.writeHead(200, {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "no-store",
      "Referrer-Policy": "no-referrer",
      "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
    });
    response.end(good ? DONE_PAGE : FAILED_PAGE);
    if (good) settle.resolve(code);
    else if (url.searchParams.get("error") === "access_denied") settle.reject(new GatewayError("The sign-in was declined."));
    else settle.reject(new GatewayError("The sign-in was not finished. Try again."));
  });
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", resolve);
  });
  const { port } = server.address();
  const timer = setTimeout(() => settle.reject(new GatewayError("The sign-in took too long. Try again.")), timeoutMs);
  result.catch(() => {}).finally(() => {
    clearTimeout(timer);
    server.close();
  });
  return {
    redirectUri: `http://127.0.0.1:${port}/callback`,
    wait: () => result,
    cancel: () => settle.reject(new GatewayError("Cancelled.")),
  };
}

module.exports = { Gateway, GatewayError, loopback, pkce, platformName };
