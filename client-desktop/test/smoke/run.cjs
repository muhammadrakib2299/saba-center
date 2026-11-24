"use strict";
/**
 * `npm run smoke`: the real program, in Electron, against the stand-in hub and gateway.
 *
 * This side (Node) runs the stand-ins and a folder of accounts, starts the program
 * (`app.cjs`, which drives its window as a person would), and checks what reached the hub.
 * Prints one JSON line; exits 0 when every step held.
 */

const { spawn } = require("node:child_process");
const fs = require("node:fs/promises");
const path = require("node:path");
const electron = require("electron");
const { VECTORS, fakeGateway, fakeHub, sessionBytes, tempFolder } = require("../helpers.cjs");

async function main() {
  const hub = await fakeHub({ tokens: new Set(["access-1", "access-2", "access-3"]) });
  const site = await fakeGateway();
  const home = await tempFolder("saba-smoke-home-");
  const accounts = await tempFolder("saba-smoke-accounts-");
  for (let index = 0; index < 3; index += 1) {
    await fs.writeFile(path.join(accounts, `90537000100${index}.session`), sessionBytes(3000 + index, index));
  }
  await fs.writeFile(path.join(accounts, "orphan.json"), "{}");
  const env = {
    ...process.env,
    SABA_DESKTOP_GATEWAY: site.base,
    SABA_DESKTOP_HUB: hub.base,
    SABA_DESKTOP_HUB_SIGNING_KEY: VECTORS.signing_public_key,
    SABA_SMOKE_HOME: home,
    SABA_SMOKE_ACCOUNTS: accounts,
    SABA_SMOKE_SHOT: process.env.SABA_SMOKE_SHOT || "",
  };
  delete env.ELECTRON_RUN_AS_NODE;
  const child = spawn(electron, [path.join(__dirname, "app.cjs")], { env, stdio: ["ignore", "pipe", "pipe"] });
  let out = "";
  let err = "";
  child.stdout.on("data", (chunk) => (out += chunk));
  child.stderr.on("data", (chunk) => (err += chunk));
  const code = await new Promise((resolve) => child.on("exit", resolve));
  await hub.close();
  await site.close();
  const line = out.trim().split(/\r?\n/).filter((text) => text.startsWith("{")).pop();
  let report = { ok: false, error: "no report", stderr: err.slice(-2000) };
  try {
    report = JSON.parse(line);
  } catch {
    // keep the "no report" answer
  }
  const [batch] = hub.batches.values();
  report.hub = batch
    ? { files: batch.files.map((file) => file.name), note: batch.note, state: batch.state }
    : null;
  const held = Boolean(
    report.ok && code === 0 && batch && batch.files.length === 3 && batch.note === "smoke" && batch.state === "received",
  );
  console.log(JSON.stringify({ held, code, ...report }));
  process.exit(held ? 0 : 1);
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
