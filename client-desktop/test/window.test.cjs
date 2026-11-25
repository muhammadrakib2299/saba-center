"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { load } = require("../config.cjs");
const { Store } = require("../lib/store.cjs");
const { shapeBatch } = require("../lib/view.cjs");
const F = require("../ui/format.js");
const { tempFolder } = require("./helpers.cjs");

test("an installed copy goes only where it was built to; a source copy may be pointed at a local hub", () => {
  const env = { SABA_DESKTOP_HUB: "http://127.0.0.1:9000", SABA_DESKTOP_HUB_SIGNING_KEY: "A".repeat(43) };
  const installed = load({ packaged: true, env, built: {} });
  assert.equal(installed.hub, "https://hub.sabamobela.com");
  assert.equal(installed.gateway, "https://center.sabamobela.com/api/v1/center");
  assert.equal(installed.project, "saba_mobela");
  assert.equal(installed.hubSigningKey, "");
  const source = load({ packaged: false, env, built: {} });
  assert.equal(source.hub, "http://127.0.0.1:9000");
  assert.equal(source.hubSigningKey, "A".repeat(43));
  assert.throws(() => load({ packaged: true, built: { hub: "http://hub.sabamobela.com" } }), /not usable/);
  assert.throws(() => load({ packaged: false, built: { hub: "http://example.com" } }), /not usable/);
  assert.equal(load({ packaged: true, built: { hubSigningKey: "short" } }).hubSigningKey, "");
});

test("what is kept is written only protected, and read back", async () => {
  const folder = await tempFolder();
  const protect = (text) => Buffer.from(Buffer.from(text).map((byte) => byte ^ 0x5a));
  const unprotect = (buffer) => Buffer.from(buffer.map((byte) => byte ^ 0x5a)).toString();
  const store = new Store({ folder, protect, unprotect });
  await store.save({ key: "PEM", signIn: { refresh_token: "r" } });
  const raw = fs.readFileSync(path.join(folder, "state.bin"));
  assert.ok(!raw.includes(Buffer.from("refresh_token")), "nothing in the clear");
  assert.deepEqual(await new Store({ folder, protect, unprotect }).load(), { key: "PEM", signIn: { refresh_token: "r" } });
  await store.save({ signIn: null });
  assert.deepEqual(await new Store({ folder, protect, unprotect }).load(), { key: "PEM" });
  const memoryOnly = new Store({ folder: path.join(folder, "none") });
  await memoryOnly.save({ key: "PEM" });
  assert.equal(fs.existsSync(path.join(folder, "none")), false, "without protection, nothing is written");
  assert.deepEqual(await memoryOnly.load(), { key: "PEM" });
});

test("a batch in plain words, each problem named by its number where this PC knows it", () => {
  const batch = shapeBatch(
    {
      batch_id: "b",
      state: "done",
      note: "n",
      file_count: 3,
      total_bytes: 999,
      files: { pending: 0 },
      accounts: { accepted: 1, duplicate: 1, rejected: 1, quarantined: 0 },
      problems: [{ position: 2, name: "f00002.sealed", state: "rejected", reason: "Not a Telethon session." }],
      created_at: "2026-11-24T10:00:00+00:00",
      committed_at: null,
      finished_at: "not a date",
    },
    ["905370000001", "905370000002", "905370000003"],
  );
  assert.equal(batch.label, "Done");
  assert.deepEqual(batch.problems, [{ position: 2, phone: "905370000003", state: "rejected", reason: "Not a Telethon session." }]);
  assert.equal(batch.finishedAt, null);
  assert.equal(shapeBatch({ state: "weird", problems: [{ position: 0 }] }, null).problems[0].phone, null);
  assert.equal(shapeBatch(null), null);
});

test("numbers and progress in words", () => {
  assert.equal(F.bytes(512), "512 B");
  assert.equal(F.bytes(1536), "1.5 KB");
  assert.equal(F.bytes(5 * 1024 * 1024), "5.0 MB");
  assert.deepEqual(F.progressText({ step: "sealing", done: 5, total: 10, batch: 1, batches: 1 }), {
    text: "Sealing 5 of 10 accounts",
    batch: "",
    percent: 50,
  });
  assert.equal(F.progressText({ step: "sending", done: 1024, total: 2048, batch: 2, batches: 3 }).batch, "Batch 2 of 3");
  assert.equal(F.progressText({ step: "idle" }), null);
  assert.equal(F.initials({ display_name: "A Client" }), "AC");
  assert.equal(F.initials({ email: "x@example.test" }), "XE");
  assert.deepEqual(F.shares({ accepted: 3, duplicate: 1, rejected: 0, quarantined: 0 }), [
    { kind: "accepted", percent: 75 },
    { kind: "duplicate", percent: 25 },
  ]);
});

test("the window can reach nothing: its page allows no connection and runs only its own scripts", () => {
  const main = fs.readFileSync(path.join(__dirname, "..", "main.cjs"), "utf8");
  assert.match(main, /"connect-src 'none'"/);
  assert.match(main, /"script-src 'self'"/);
  assert.match(main, /sandbox: true/);
  assert.match(main, /contextIsolation: true/);
  assert.match(main, /nodeIntegration: false/);
  const html = fs.readFileSync(path.join(__dirname, "..", "ui", "index.html"), "utf8");
  assert.doesNotMatch(html, /<script>(?!<\/script>)/, "no inline script");
  assert.doesNotMatch(html, /\son[a-z]+=/i, "no inline handlers");
  const app = fs.readFileSync(path.join(__dirname, "..", "ui", "app.js"), "utf8");
  assert.doesNotMatch(app, /innerHTML|insertAdjacentHTML|eval\(|new Function/, "text only, never markup");
});

test("the window is the program its shortcuts name: the appId, on Windows, before the one-copy lock", () => {
  // The installer stamps the shortcuts with build.appId as their AppUserModelID; a window that
  // takes another shows a second taskbar button beside a pinned one (install review, second pass).
  const { build } = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "package.json"), "utf8"));
  const main = fs.readFileSync(path.join(__dirname, "..", "main.cjs"), "utf8");
  const said = `if (process.platform === "win32") app.setAppUserModelId("${build.appId}");`;
  assert.equal(main.split("app.setAppUserModelId(").length - 1, 1);
  assert.ok(main.includes(said), said);
  assert.ok(main.indexOf(said) < main.indexOf("app.requestSingleInstanceLock()"));
});
