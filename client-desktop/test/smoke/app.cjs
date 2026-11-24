"use strict";
/**
 * The program as `run.cjs` starts it: the browser played by `shell.openExternal` (it calls the
 * loopback address back with a code), the folder dialog answered with the test's folder, and
 * the window driven as a person would. Prints one JSON line; exits 0 when every step held.
 */

const electron = require("electron");

const { app, dialog, shell } = electron;

app.setPath("userData", process.env.SABA_SMOKE_HOME);
shell.openExternal = async (url) => {
  const asked = new URL(url);
  const back = new URL(asked.searchParams.get("redirect_uri"));
  back.searchParams.set("state", asked.searchParams.get("state"));
  back.searchParams.set("code", "smoke-code");
  setTimeout(() => fetch(back).catch(() => {}), 200);
};
dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [process.env.SABA_SMOKE_ACCOUNTS] });

const DRIVE = `(async () => {
  const $ = (id) => document.getElementById(id);
  const until = async (check, what, ms = 20000) => {
    const end = Date.now() + ms;
    while (Date.now() < end) {
      const value = check();
      if (value) return value;
      await new Promise((resolve) => setTimeout(resolve, 50));
    }
    throw new Error("timed out: " + what);
  };
  const steps = {};
  steps.noNode = typeof require === "undefined" && typeof process === "undefined";
  steps.networkBlocked = await fetch(${JSON.stringify(process.env.SABA_DESKTOP_HUB)} + "/hub/v1/intake/key").then(() => false, () => true);
  await until(() => !$("signed-out").hidden, "the signed-out page");
  $("sign-in").click();
  await until(() => !$("signed-in").hidden, "signed in");
  steps.who = $("who-name").textContent;
  $("pick").click();
  await until(() => !$("picked").hidden, "the folder checked");
  steps.ready = $("ready-count").textContent;
  steps.leftOut = $("problem-count").textContent;
  $("note").value = "smoke";
  $("problems").open = true;
  return steps;
})()`;

const SEND = `(async () => {
  const $ = (id) => document.getElementById(id);
  const until = async (check, what, ms = 20000) => {
    const end = Date.now() + ms;
    while (Date.now() < end) {
      const value = check();
      if (value) return value;
      await new Promise((resolve) => setTimeout(resolve, 50));
    }
    throw new Error("timed out: " + what);
  };
  const steps = {};
  $("send").click();
  await until(() => !$("result").hidden && $("result").textContent.startsWith("Sent"), "sent");
  steps.result = $("result").textContent;
  await until(() => document.querySelectorAll("#batches .batch").length === 1, "the delivery listed");
  steps.delivery = document.querySelector("#batches .batch .badge").textContent;
  steps.dark = getComputedStyle(document.body).backgroundColor;
  return steps;
})()`;

app.on("browser-window-created", (_event, window) => {
  window.webContents.once("did-finish-load", async () => {
    let code = 1;
    try {
      const steps = await window.webContents.executeJavaScript(DRIVE, true);
      if (process.env.SABA_SMOKE_SHOT) {
        const picked = await window.webContents.capturePage();
        require("node:fs").writeFileSync(process.env.SABA_SMOKE_SHOT.replace(/\.png$/, "-picked.png"), picked.toPNG());
      }
      Object.assign(steps, await window.webContents.executeJavaScript(SEND, true));
      const ok =
        steps.noNode &&
        steps.networkBlocked &&
        steps.who === "A Client" &&
        steps.ready === "3" &&
        steps.leftOut === "1" &&
        steps.delivery === "Waiting to be checked";
      code = ok ? 0 : 1;
      if (process.env.SABA_SMOKE_SHOT) {
        // A picture of the window as the person sees it, for a look by eye.
        await window.webContents.executeJavaScript(
          `document.querySelector("#batches details") && (document.querySelector("#batches details").open = true)`,
        );
        const image = await window.webContents.capturePage();
        require("node:fs").writeFileSync(process.env.SABA_SMOKE_SHOT, image.toPNG());
      }
      console.log(JSON.stringify({ ok, steps }));
    } catch (error) {
      console.log(JSON.stringify({ ok: false, error: String(error && error.message ? error.message : error) }));
    } finally {
      app.exit(code);
    }
  });
});

require("../../main.cjs");
