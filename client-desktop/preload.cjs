"use strict";
/**
 * The window's only way out: a few named requests to the main process, and its progress.
 * No Node, no file, no network in the window (`main.cjs` refuses anything else).
 */

const { contextBridge, ipcRenderer } = require("electron");

const ask = (channel, ...args) => ipcRenderer.invoke(channel, ...args);

contextBridge.exposeInMainWorld("saba", {
  state: () => ask("state"),
  signIn: () => ask("sign-in"),
  cancelSignIn: () => ask("cancel-sign-in"),
  signOut: () => ask("sign-out"),
  pickFolder: () => ask("pick-folder"),
  clearFolder: () => ask("clear-folder"),
  send: (note) => ask("send", typeof note === "string" ? note.slice(0, 200) : null),
  sendWaiting: () => ask("send-waiting"),
  discard: (batchId) => ask("discard", String(batchId)),
  deliveries: () => ask("deliveries"),
  onProgress: (listener) => {
    const relay = (_event, progress) => listener(progress);
    ipcRenderer.on("progress", relay);
    return () => ipcRenderer.removeListener("progress", relay);
  },
});
