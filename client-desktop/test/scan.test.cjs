"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { scan } = require("../lib/scan.cjs");
const { sessionBytes, tempFolder } = require("./helpers.cjs");

async function put(folder, name, data) {
  const file = path.join(folder, name);
  await fs.mkdir(path.dirname(file), { recursive: true });
  await fs.writeFile(file, data);
}

test("a folder's accounts, and what would be refused, said before anything leaves", async () => {
  const folder = await tempFolder();
  await put(folder, "905370000001.session", sessionBytes(4096, 1));
  await put(folder, "905370000001.json", '{"app_id": 1}');
  await put(folder, "more/+905370000002.session", sessionBytes(2048, 2));
  await put(folder, "notes.session", sessionBytes(1024, 3));
  await put(folder, "905370000003.session", Buffer.from("not sqlite at all"));
  await put(folder, "905370000004.json", "{}");
  await put(folder, "905370000005.session", sessionBytes(1024, 5));
  await put(folder, "905370000005.json", "[1, 2]");
  await put(folder, "zz/905370000001.session", sessionBytes(1024, 6));
  await put(folder, "a/b/c/d/e/905370000009.session", sessionBytes(1024, 9));
  await put(folder, "readme.txt", "hello");

  const { accounts, problems } = await scan(folder);

  assert.deepEqual(accounts.map((account) => account.phone).sort(), ["905370000001", "905370000002"]);
  const first = accounts.find((account) => account.phone === "905370000001");
  assert.deepEqual(first.files.map((file) => [file.name, file.size]), [
    ["905370000001.session", 4096],
    ["905370000001.json", 13],
  ]);
  // The name the hub gets is the number alone, whatever the file was called here.
  assert.deepEqual(accounts.find((account) => account.phone === "905370000002").files[0].name, "905370000002.session");
  const reasons = Object.fromEntries(problems.map((problem) => [problem.name, problem.reason]));
  assert.equal(reasons["notes.session"], "Its name is not a phone number.");
  assert.equal(reasons["905370000003.session"], "It is not a Telethon session.");
  assert.equal(reasons["905370000004.json"], "There is no session file beside it.");
  assert.equal(reasons["905370000005.json"], "It is not a sidecar (JSON).");
  assert.ok(problems.some((problem) => problem.reason === "The same number is in this folder twice."));
  // Five levels down is further than an export goes: not read.
  assert.ok(!accounts.some((account) => account.phone === "905370000009"));
});

test("an empty or missing folder has no accounts and no problems", async () => {
  const folder = await tempFolder();
  assert.deepEqual(await scan(folder), { accounts: [], problems: [] });
  assert.deepEqual(await scan(path.join(folder, "missing")), { accounts: [], problems: [] });
});
