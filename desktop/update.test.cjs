"use strict";

// The window's half of Saba Center updating itself (`update.cjs`, 2026-11-29): what it asks its
// server, that it runs only what the website named, and how it starts the installer.
//
//   node --test update.test.cjs

const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");

const { POLL_MS, askServer, sha256Of, verified, runInstaller } = require("./update.cjs");

/** A server on this machine answering `GET /api/v1/system/update` with `status` and `body`. */
function aServer(status, body) {
  return new Promise((resolve) => {
    const asked = [];
    const server = http.createServer((request, response) => {
      asked.push({ path: request.url, method: request.method, header: request.headers["x-requested-with"] });
      response.writeHead(status, { "Content-Type": "application/json" });
      response.end(body);
    });
    server.listen(0, "127.0.0.1", () => resolve({ server, port: server.address().port, asked }));
  });
}

function anInstaller(content = "MZ a synthetic installer") {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "saba-update-"));
  const file = path.join(folder, "Saba-Center-Setup-0.2.3.exe");
  fs.writeFileSync(file, content);
  return { file, sha256: crypto.createHash("sha256").update(content).digest("hex") };
}

test("it asks its own server every half minute", () => {
  assert.equal(POLL_MS, 30_000);
});

test("the server's answer is what the window acts on", async () => {
  const said = { ready: true, version: "0.2.3", path: "C:\\x.exe", sha256: "a".repeat(64), install: false };
  const { server, port, asked } = await aServer(200, JSON.stringify(said));
  try {
    assert.deepEqual(await askServer("127.0.0.1", port), said);
    assert.deepEqual(asked, [{ path: "/api/v1/system/update", method: "GET", header: "tg-sell" }]);
  } finally {
    server.close();
  }
});

test("a refusal, a body that is not one, or no server at all is no update", async () => {
  for (const [status, body] of [
    [403, '{"error":{"code":"auth.forbidden"}}'],
    [200, "not json"],
    [200, "[1, 2]"],
  ]) {
    const { server, port } = await aServer(status, body);
    try {
      assert.deepEqual(await askServer("127.0.0.1", port), { ready: false }, `${status} ${body}`);
    } finally {
      server.close();
    }
  }
  const { server, port } = await aServer(200, "{}");
  server.close();
  await new Promise((resolve) => server.on("close", resolve));
  assert.deepEqual(await askServer("127.0.0.1", port), { ready: false }, "nothing listening");
});

test("only the bytes the website named are run", async () => {
  const { file, sha256 } = anInstaller();
  assert.equal(await sha256Of(file), sha256);

  assert.equal(await verified({ ready: true, path: file, sha256 }), true);
  assert.equal(await verified({ ready: true, path: file, sha256: sha256.toUpperCase() }), true);
  assert.equal(await verified({ ready: true, path: file, sha256: "0".repeat(64) }), false, "other bytes");
  assert.equal(await verified({ ready: false, path: file, sha256 }), false, "not ready");
  assert.equal(await verified({ ready: true, path: `${file}.missing.exe`, sha256 }), false, "gone");
  assert.equal(await verified({ ready: true, path: file.replace(/\.exe$/, ".bat"), sha256 }), false, "not an installer");
  assert.equal(await verified({ ready: true, path: file, sha256: "short" }), false, "not a SHA-256");
  assert.equal(await verified(null), false);
});

test("the installer starts as a silent update that outlives the window", () => {
  const started = [];
  const spawn = (file, args, options) => {
    started.push({ file, args, options });
    return { unref: () => started.push("unref") };
  };

  assert.deepEqual(runInstaller("C:\\u\\Saba-Center-Setup-0.2.3.exe", { relaunch: true, spawn }), [
    "/S",
    "--updated",
    "--force-run",
  ]);
  assert.deepEqual(runInstaller("C:\\u\\Saba-Center-Setup-0.2.3.exe", { spawn }), ["/S", "--updated"]);

  assert.equal(started[0].file, "C:\\u\\Saba-Center-Setup-0.2.3.exe");
  assert.deepEqual(started[0].options, { detached: true, stdio: "ignore", windowsHide: false });
  assert.equal(started[1], "unref", "the window does not wait for it");
});
