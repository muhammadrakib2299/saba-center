"use strict";
/**
 * Saba MoBeLa Desktop (H-23, D225): the clients' own program, and nothing of the team's (D187).
 *
 * A client signs in in their own browser at sabamobela.com (D185), chooses a folder of account
 * files, and the files are checked here, sealed to the hub's signed intake key (D189, D223), and
 * sent to the hub in resumable pieces (D222); what the hub made of them comes back as each
 * batch's status. The program opens no port but the one-time sign-in listener on 127.0.0.1,
 * holds no secret but its own installation key, and its window can reach nothing on the network:
 * every call is made here, in the main process.
 */

const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const {
  app,
  BrowserWindow,
  dialog,
  ipcMain,
  Menu,
  nativeTheme,
  protocol,
  safeStorage,
  session: sessions,
  shell,
} = require("electron");

const { load } = require("./config.cjs");
const { Clock } = require("./lib/clock.cjs");
const { Gateway, loopback, pkce } = require("./lib/gateway.cjs");
const { Hub } = require("./lib/hub.cjs");
const { fromPem, newKey, toPem } = require("./lib/keys.cjs");
const { scan } = require("./lib/scan.cjs");
const { deliverWaiting, discard, phonesOf, sendAccounts, waiting } = require("./lib/send.cjs");
const { Session, SignedOut } = require("./lib/session.cjs");
const { Store } = require("./lib/store.cjs");
const { shapeBatch } = require("./lib/view.cjs");

const UI = path.join(__dirname, "ui");
const ORIGIN = "app://ui";
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml" };
const CSP = [
  "default-src 'none'",
  "script-src 'self'",
  "style-src 'self'",
  "img-src 'self' data:",
  "connect-src 'none'",
  "base-uri 'none'",
  "form-action 'none'",
  "frame-ancestors 'none'",
].join("; ");

protocol.registerSchemesAsPrivileged([{ scheme: "app", privileges: { standard: true, secure: true } }]);
app.enableSandbox();
// The window is the program its shortcuts name (install review, second pass; the team's program
// does the same, D240). The installer gives the Start-menu and desktop shortcuts the appId as
// their AppUserModelID, and Windows puts a running window under a taskbar pin by that ID: without
// it, the program opened from a pin showed a second button beside it. It must equal `build.appId`
// in package.json, which electron-builder leaves out of the copy it packs; a test holds the two.
if (process.platform === "win32") app.setAppUserModelId("com.sabamobela.desktop");
if (!app.requestSingleInstanceLock()) app.quit();

let settings = null;
let parts = null;
let window = null;
let picked = null;
let signingIn = null;
let busy = false;

function tell(progress) {
  if (window && !window.isDestroyed()) window.webContents.send("progress", progress);
}

/** The calls to the website and the hub: Chromium's network stack (the PC's proxy and its
 *  certificates), in a session of their own that the window cannot use. */
function apiFetch() {
  const api = sessions.fromPartition("saba-api", { cache: false });
  api.setPermissionRequestHandler((_contents, _permission, answer) => answer(false));
  if (typeof api.fetch === "function") return (url, init) => api.fetch(url, init);
  return globalThis.fetch;
}

async function boot() {
  settings = load({ packaged: app.isPackaged, env: process.env });
  const kept = safeStorage.isEncryptionAvailable();
  const store = new Store({
    folder: app.getPath("userData"),
    protect: kept ? (text) => safeStorage.encryptString(text) : null,
    unprotect: kept ? (buffer) => safeStorage.decryptString(buffer) : null,
  });
  const saved = await store.load();
  let key = null;
  try {
    key = saved.key ? fromPem(saved.key) : null;
  } catch {
    key = null;
  }
  if (!key) {
    // A new installation: a sign-in kept from before was bound to another key, and goes.
    key = newKey();
    await store.save({ key: toPem(key), signIn: null });
    saved.signIn = null;
  }
  const clock = new Clock();
  const fetchImpl = apiFetch();
  const version = app.getVersion();
  const gateway = new Gateway({
    base: settings.gateway,
    project: settings.project,
    privateKey: key,
    version,
    deviceName: os.hostname(),
    clock,
    fetchImpl,
  });
  const session = new Session({ gateway, saved: saved.signIn || null, onChange: (tokens) => store.save({ signIn: tokens }) });
  const hub = new Hub({
    base: settings.hub,
    privateKey: key,
    token: (options) => session.accessToken(options),
    signingKey: settings.hubSigningKey,
    version,
    clock,
    fetchImpl,
  });
  const folder = app.getPath("userData");
  parts = { store, gateway, session, hub, outbox: path.join(folder, "outbox"), sentDir: path.join(folder, "sent") };
}

function summary(found) {
  if (!found) return null;
  return {
    name: found.name,
    accounts: found.accounts.length,
    bytes: found.accounts.reduce((sum, account) => sum + account.files.reduce((s, file) => s + file.size, 0), 0),
    problems: found.problems.slice(0, 200),
    problemCount: found.problems.length,
  };
}

async function status() {
  const queue = await waiting(parts.outbox);
  return {
    version: app.getVersion(),
    signedIn: parts.session.signedIn,
    member: parts.session.member,
    keptSignIn: parts.store.kept,
    ready: Boolean(settings.hubSigningKey),
    picked: summary(picked),
    waiting: queue.map(({ batchId, accounts, bytes, note, madeAt, filesUp }) => ({ batchId, accounts, bytes, note, madeAt, filesUp })),
    busy,
  };
}

/** Everything in the outbox sent, without holding the window up; told as progress. */
async function sendWaiting() {
  if (busy || !parts.session.signedIn) return;
  const queue = await waiting(parts.outbox);
  if (!queue.length) return;
  busy = true;
  try {
    await deliverWaiting(parts.hub, parts.outbox, tell, { sentDir: parts.sentDir });
    tell({ step: "sent" });
  } catch (error) {
    tell({ step: "stopped", message: error.message, signedOut: error instanceof SignedOut });
  } finally {
    busy = false;
    tell({ step: "idle" });
  }
}

/** The hub's batches, each problem named by its number where this PC still knows it. */
async function shaped(batches) {
  const out = [];
  for (const raw of batches) {
    const phones = raw && raw.problems && raw.problems.length ? await phonesOf(parts.sentDir, raw.batch_id) : null;
    const batch = shapeBatch(raw, phones);
    if (batch) out.push(batch);
  }
  return out;
}

function handle(channel, work) {
  ipcMain.handle(channel, async (event, ...args) => {
    const from = event.senderFrame ? String(event.senderFrame.url) : "";
    if (!from.startsWith(`${ORIGIN}/`)) return { ok: false, error: "Refused." };
    try {
      return { ok: true, value: await work(...args) };
    } catch (error) {
      return {
        ok: false,
        error: error && error.message ? error.message : "Something went wrong.",
        code: (error && error.code) || "",
        signedOut: error instanceof SignedOut,
      };
    }
  });
}

function wire() {
  handle("state", () => status());

  handle("sign-in", async () => {
    if (signingIn) throw new Error("The sign-in is already open in your browser.");
    const { verifier, challenge, state } = pkce();
    const listener = await loopback({ state });
    signingIn = listener;
    try {
      await shell.openExternal(parts.gateway.authorizeUrl({ state, challenge, redirectUri: listener.redirectUri }));
      const code = await listener.wait();
      await parts.session.adopt(await parts.gateway.token({ code, verifier, redirectUri: listener.redirectUri }));
      if (window && !window.isDestroyed()) {
        if (window.isMinimized()) window.restore();
        window.focus();
      }
      setImmediate(sendWaiting);
      return status();
    } finally {
      listener.cancel();
      signingIn = null;
    }
  });

  handle("cancel-sign-in", () => {
    if (signingIn) signingIn.cancel();
    return true;
  });

  handle("sign-out", async () => {
    if (busy) throw new Error("Wait until the sending stops, then sign out.");
    let token = null;
    try {
      token = await parts.session.accessToken();
    } catch {
      token = null;
    }
    if (token) await parts.gateway.signOut(token);
    await parts.session.forget();
    picked = null;
    return status();
  });

  handle("pick-folder", async () => {
    if (busy) throw new Error("Wait until the sending stops.");
    const answer = await dialog.showOpenDialog(window, {
      title: "Choose the folder with the account files",
      properties: ["openDirectory"],
    });
    if (answer.canceled || !answer.filePaths.length) return summary(picked);
    const folder = answer.filePaths[0];
    const found = await scan(folder);
    picked = { name: path.basename(folder) || folder, ...found };
    return summary(picked);
  });

  handle("clear-folder", () => {
    if (!busy) picked = null;
    return null;
  });

  handle("send", async (note) => {
    if (busy) throw new Error("Sending is already going on.");
    if (!picked || !picked.accounts.length) throw new Error("Choose a folder with accounts first.");
    busy = true;
    try {
      const accounts = picked.accounts;
      const results = await sendAccounts({
        hub: parts.hub,
        accounts,
        outbox: parts.outbox,
        note,
        progress: tell,
        sentDir: parts.sentDir,
      });
      picked = null;
      return { batches: await shaped(results), accounts: accounts.length };
    } finally {
      busy = false;
      tell({ step: "idle" });
    }
  });

  handle("send-waiting", async () => {
    if (busy) throw new Error("Sending is already going on.");
    busy = true;
    try {
      const results = await deliverWaiting(parts.hub, parts.outbox, tell, { sentDir: parts.sentDir });
      return { batches: await shaped(results) };
    } finally {
      busy = false;
      tell({ step: "idle" });
    }
  });

  handle("discard", async (batchId) => {
    if (busy) throw new Error("Wait until the sending stops.");
    await discard(parts.hub, parts.outbox, String(batchId));
    return status();
  });

  handle("deliveries", async () => shaped(await parts.hub.batches(30)));
}

function serveUi() {
  protocol.handle("app", async (request) => {
    const url = new URL(request.url);
    const relative = decodeURIComponent(url.pathname).replace(/^\/+/, "") || "index.html";
    const file = path.normalize(path.join(UI, relative));
    const type = TYPES[path.extname(file)];
    if (url.host !== "ui" || !file.startsWith(UI + path.sep) || !type) return new Response("", { status: 404 });
    try {
      const body = await fs.promises.readFile(file);
      return new Response(body, {
        headers: {
          "Content-Type": type,
          "Content-Security-Policy": CSP,
          "X-Content-Type-Options": "nosniff",
          "Cache-Control": "no-store",
        },
      });
    } catch {
      return new Response("", { status: 404 });
    }
  });
}

function lockDown() {
  const ui = sessions.defaultSession;
  ui.setPermissionRequestHandler((_contents, _permission, answer) => answer(false));
  ui.setPermissionCheckHandler(() => false);
  // The window reaches nothing: its pages come from app://ui, and every call is made here.
  ui.webRequest.onBeforeRequest({ urls: ["http://*/*", "https://*/*", "ws://*/*", "wss://*/*"] }, (_details, answer) =>
    answer({ cancel: true }),
  );
  app.on("web-contents-created", (_event, contents) => {
    contents.setWindowOpenHandler(() => ({ action: "deny" }));
    contents.on("will-navigate", (event, url) => {
      if (!String(url).startsWith(`${ORIGIN}/`)) event.preventDefault();
    });
    contents.on("will-redirect", (event, url) => {
      if (!String(url).startsWith(`${ORIGIN}/`)) event.preventDefault();
    });
    contents.on("will-attach-webview", (event) => event.preventDefault());
  });
}

function open() {
  window = new BrowserWindow({
    width: 1040,
    height: 760,
    minWidth: 400,
    minHeight: 560,
    title: "Saba MoBeLa Desktop",
    show: false,
    autoHideMenuBar: true,
    backgroundColor: nativeTheme.shouldUseDarkColors ? "#11141a" : "#f5f6f8",
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      webSecurity: true,
      spellcheck: false,
      devTools: !app.isPackaged,
    },
  });
  window.once("ready-to-show", () => window.show());
  window.on("close", (event) => {
    if (!busy) return;
    const choice = dialog.showMessageBoxSync(window, {
      type: "question",
      buttons: ["Keep sending", "Close"],
      defaultId: 0,
      cancelId: 0,
      message: "Sending is not finished.",
      detail: "What is not sent yet stays on this PC, sealed, and is sent the next time you open the app.",
    });
    if (choice === 0) event.preventDefault();
  });
  window.on("closed", () => {
    window = null;
  });
  window.loadURL(`${ORIGIN}/index.html`);
}

app.on("second-instance", () => {
  if (!window) return;
  if (window.isMinimized()) window.restore();
  window.focus();
});

app.on("window-all-closed", () => app.quit());

app.whenReady().then(async () => {
  Menu.setApplicationMenu(null);
  lockDown();
  serveUi();
  try {
    await boot();
  } catch (error) {
    dialog.showErrorBox("Saba MoBeLa Desktop", error.message);
    app.quit();
    return;
  }
  wire();
  open();
  setTimeout(sendWaiting, 1500);
});
