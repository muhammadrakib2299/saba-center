const { app, BrowserWindow, dialog, nativeTheme, session, shell } = require("electron");
const fs = require("node:fs");
const { spawn } = require("node:child_process");
const http = require("node:http");
const path = require("node:path");

// The port is the same at every start, so the page's address is, and what a person chose in
// the app is still chosen the next time it is opened (`port.cjs`).
const { choosePort } = require("./port.cjs");
// Closing the app asks its server to stop, and ends it outright only if it has not (`stop.cjs`).
const { isRunning, stopServer, writeStopMark } = require("./stop.cjs");
// A start that does not finish says why and what can be done, and the server's console is kept
// in a file for it (`startup.cjs`).
const { CONSOLE_LOG, lastLines, openConsoleLog, whyItDidNotStart } = require("./startup.cjs");

const HOST = "127.0.0.1";
const STARTUP_TIMEOUT_MS = 120_000;

let backend;
let backendPort = null;
/** How the server ended, once it has: `{ kind: "launch", error }` when it could not be started at
 *  all, `{ kind: "exit", code, signal }` when it stopped. Null while it runs. */
let backendEnded = null;
/** The file this start's server writes its console to, or null when there is none. */
let backendConsole = null;
let mainWindow;
let quitting = false;
/** `http://127.0.0.1:<port>`, once the port is known. Until then no page is the app's. */
let trustedOrigin = null;

function userDataDirectory() {
  const localAppData =
    process.env.LOCALAPPDATA ||
    path.join(path.dirname(app.getPath("appData")), "Local");
  return path.join(localAppData, "TG Sell Automations");
}

/** The server's log folder (`settings.logs_dir`): `app.jsonl`, and the console's file beside it. */
function logsDirectory() {
  return path.join(userDataDirectory(), "data", "logs");
}

function isHealthy(port) {
  return new Promise((resolve) => {
    const request = http.get(
      { host: HOST, port, path: "/api/v1/health", timeout: 1_000 },
      (response) => {
        response.resume();
        resolve(response.statusCode === 200);
      },
    );
    request.once("timeout", () => request.destroy());
    request.once("error", () => resolve(false));
  });
}

/** Wait until the server answers: null when it does, else how the wait ended (`backendEnded`, or
 *  `{ kind: "timeout" }`). */
async function waitForBackend(port) {
  const deadline = Date.now() + STARTUP_TIMEOUT_MS;
  for (;;) {
    if (backendEnded !== null) return backendEnded;
    if (await isHealthy(port)) return null;
    if (Date.now() >= deadline) return { kind: "timeout" };
    await new Promise((resolve) => setTimeout(resolve, 400));
  }
}

function backendExecutable() {
  const executable = process.platform === "win32" ? "tgsell-backend.exe" : "tgsell-backend";
  const directory = app.isPackaged
    ? path.join(process.resourcesPath, "backend")
    : path.join(__dirname, "resources", "backend");
  return path.join(directory, executable);
}

function startBackend(port) {
  const userData = userDataDirectory();
  const dataDirectory = path.join(userData, "data");

  fs.mkdirSync(userData, { recursive: true });
  fs.mkdirSync(dataDirectory, { recursive: true });

  // Its console goes into its log folder, kept for what never reaches its own log (A3). Nothing
  // reads the process's output here; without the file it goes nowhere, as it always did.
  const consoleLog = openConsoleLog(logsDirectory());
  backendConsole = consoleLog === null ? null : path.join(logsDirectory(), CONSOLE_LOG);
  backendPort = port;
  backendEnded = null;
  let child;
  try {
    child = spawn(backendExecutable(), [], {
      cwd: userData,
      windowsHide: true,
      stdio: consoleLog === null ? "ignore" : ["ignore", consoleLog, consoleLog],
      env: {
        ...process.env,
        TGSELL_DATA_DIR: dataDirectory,
        TGSELL_HOST: HOST,
        TGSELL_PORT: String(port),
        TGSELL_OPEN_BROWSER: "false",
        // This window is ours, with Windows' own frame and our own Exit (D237). Without this the
        // server took it for start.bat's Chromium window, found it by its title right after
        // sign-in and took its title bar off, and offered start.bat's parts that are not here.
        TGSELL_WINDOW_SHELL: "electron",
      },
    });
  } catch (error) {
    // Most of what keeps Windows from starting a program is thrown here rather than said as an
    // event: a file an antivirus holds is `spawn UNKNOWN`, or EPERM.
    backendEnded = { kind: "launch", error };
    return;
  } finally {
    // The server has its own handle to the file now.
    if (consoleLog !== null) fs.closeSync(consoleLog);
  }
  backend = child;

  child.on("error", (error) => {
    // A file that is not there is said this way, with no pid: it never ran.
    if (child.pid === undefined) backendEnded ??= { kind: "launch", error };
  });
  child.once("exit", (code, signal) => {
    backendEnded ??= { kind: "exit", code, signal };
    // While the app starts, the wait for the server says why. After that, it was in use.
    if (quitting || !mainWindow) return;
    sayWhyAndAsk({ kind: "stopped", code, signal }).then(doAsChosen);
  });
}

/**
 * A start that did not finish, or a server that stopped later: say why and what can be done
 * (`startup.cjs`), until the person chooses. *Open log folder* opens it and asks again. Resolves
 * with "wait", "again" or "close".
 */
async function sayWhyAndAsk(ending) {
  const logs = logsDirectory();
  const words = whyItDidNotStart(ending, {
    executable: backendExecutable(),
    logs,
    lines: backendConsole === null ? [] : lastLines(backendConsole),
  });
  const options = {
    type: words.type,
    title: words.title,
    message: words.message,
    detail: words.detail,
    buttons: words.buttons,
    defaultId: words.choices.indexOf(words.choices.includes("wait") ? "wait" : "again"),
    cancelId: words.choices.indexOf("close"),
    noLink: true,
  };
  for (;;) {
    const { response } =
      mainWindow && !mainWindow.isDestroyed()
        ? await dialog.showMessageBox(mainWindow, options)
        : await dialog.showMessageBox(options);
    const choice = words.choices[response] || "close";
    if (choice !== "folder") return choice;
    try {
      fs.mkdirSync(logs, { recursive: true });
    } catch {
      // Opened or not, the question is asked again.
    }
    await shell.openPath(logs);
  }
}

/** *Try again* starts the app afresh once this one has quit; *Close* quits. Either way the quit
 *  stops the server first, if it is still running (`before-quit`). */
function doAsChosen(choice) {
  if (choice === "again") app.relaunch();
  app.quit();
}

/**
 * A start that did not finish: say why, and do as the person chooses. Resolves with the choice;
 * on "wait" the startup window is back and the wait goes on.
 *
 * That window is hidden while the question is asked, not closed: closed, it would be the last
 * window, and the app would quit under the question (`window-all-closed`).
 */
async function whatNow(ending) {
  if (splashWindow && !splashWindow.isDestroyed()) splashWindow.hide();
  const choice = await sayWhyAndAsk(ending);
  if (choice === "wait") {
    if (splashWindow && !splashWindow.isDestroyed()) splashWindow.show();
  } else {
    doAsChosen(choice);
  }
  return choice;
}

/*
 * The startup window (2026-11-13). The server takes a few seconds to come up, and until this
 * existed nothing at all was on screen in that time — a click that seemed to do nothing, so
 * people clicked again. Now the name and "Starting" appear at once, in the app's own colours
 * (light or dark, as Windows is set), and give way to the app the moment its window is ready.
 * Static HTML from a data URL: no script runs in it, nothing is fetched.
 */
let splashWindow = null;

const SPLASH_HTML = `<!doctype html><html><head><meta charset="utf-8"><title>Saba Center</title>
<style>
  :root { --app:#F5F5F3; --ink:#1C1A19; --muted:#514D4A; --line:#E4E2DF; --accent:#C9230A; }
  @media (prefers-color-scheme: dark) {
    :root { --app:#0F0E0E; --ink:#F3F2F2; --muted:#B8B3B3; --line:#2B2828; --accent:#F26A52; }
  }
  html, body { margin:0; height:100%; background:var(--app); color:var(--ink);
    font-family:Archivo,"Segoe UI",system-ui,sans-serif; -webkit-user-select:none; }
  body { display:flex; flex-direction:column; align-items:center; justify-content:center; gap:14px;
    border:1px solid var(--line); box-sizing:border-box; -webkit-app-region:drag; }
  .name { display:flex; align-items:center; gap:10px; font-size:26px; font-weight:800; letter-spacing:-0.01em; }
  .mark { display:grid; grid-template-columns:11px 11px; gap:4px; width:26px; height:26px; }
  .mark i { display:block; background:var(--ink); } .mark i:first-child, .mark i:last-child { background:var(--accent); }
  .wave i { animation:wave 1.2s cubic-bezier(.45,0,.55,1) infinite both; }
  .wave i:nth-child(2) { animation-delay:150ms; } .wave i:nth-child(4) { animation-delay:300ms; } .wave i:nth-child(3) { animation-delay:450ms; }
  @keyframes wave { 0%,70%,100% { transform:scale(1); opacity:1; } 35% { transform:scale(.55); opacity:.35; } }
  @media (prefers-reduced-motion: reduce) { .wave i { animation:none; } }
  .line { font-size:13px; color:var(--muted); }
  .bar { width:160px; height:2px; background:var(--line); overflow:hidden; }
  .bar i { display:block; width:40%; height:100%; background:var(--accent);
    animation:slide 1.4s ease-in-out infinite; }
  @keyframes slide { from { transform:translateX(-100%); } to { transform:translateX(250%); } }
  @media (prefers-reduced-motion: reduce) { .bar i { animation:none; width:100%; } }
</style></head><body>
  <div class="name"><span class="mark wave"><i></i><i></i><i></i><i></i></span>Saba Center</div>
  <div class="line">Starting…</div>
</body></html>`;

function showSplash() {
  splashWindow = new BrowserWindow({
    width: 420,
    height: 240,
    frame: false,
    resizable: false,
    maximizable: false,
    fullscreenable: false,
    center: true,
    show: true,
    backgroundColor: nativeTheme.shouldUseDarkColors ? "#0F0E0E" : "#F5F5F3",
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      javascript: false,
    },
  });
  splashWindow.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(SPLASH_HTML)}`);
  splashWindow.on("closed", () => {
    splashWindow = null;
  });
}

function closeSplash() {
  if (splashWindow && !splashWindow.isDestroyed()) splashWindow.close();
}

function createMainWindow(url) {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 960,
    minWidth: 1024,
    minHeight: 720,
    show: false,
    autoHideMenuBar: true,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  mainWindow.once("ready-to-show", () => {
    mainWindow.show();
    closeSplash();
  });
  mainWindow.loadURL(url).catch((error) => {
    dialog.showErrorBox("Saba Center could not open", error.message);
    app.quit();
  });
  mainWindow.on("close", (event) => {
    if (quitting) return;
    event.preventDefault();
    dialog
      .showMessageBox(mainWindow, {
        type: "question",
        buttons: ["Exit", "Cancel"],
        defaultId: 1,
        cancelId: 1,
        title: "Exit Saba Center?",
        message: "Exit Saba Center?",
        detail: "Background work stops until you open it again.",
      })
      .then(({ response }) => {
        if (response === 0) {
          quitting = true;
          app.quit();
        }
      });
  });

  mainWindow.on("closed", () => {
    mainWindow = null;
  });
}

/*
 * What a page may open, and where it may go (2026-11-19).
 *
 * Until now every window a page asked for was refused. That kept other people's sites out of
 * this window, and it also made two of the app's own buttons do nothing at all in the
 * installed app: *API reference* (Help, and the API keys page) asks for a window of its own.
 *
 * - The app's own address, in a new window: allowed, as a plain window with the same guards.
 * - Somebody else's site: handed to the person's own browser, and only as http or https, so a
 *   link can never start a program or open a file through this app.
 * - Anything else: refused, as before.
 *
 * And no window, the first or one opened from it, may be taken anywhere but the app's own
 * address. Set for every page as it is made, so a window opened later cannot be without it.
 */
function isTheApps(target) {
  if (trustedOrigin === null) return false;
  try {
    return new URL(target).origin === trustedOrigin;
  } catch {
    return false;
  }
}

function whatAPageMayOpen({ url }) {
  if (isTheApps(url)) {
    return {
      action: "allow",
      overrideBrowserWindowOptions: {
        width: 1100,
        height: 800,
        autoHideMenuBar: true,
        webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true },
      },
    };
  }
  let protocol = "";
  try {
    protocol = new URL(url).protocol;
  } catch {
    // Not an address at all: refused below.
  }
  if (protocol === "https:" || protocol === "http:") {
    // The browser not opening is nothing this app can mend; the click simply does nothing.
    shell.openExternal(url).catch(() => {});
  }
  return { action: "deny" };
}

app.on("web-contents-created", (_event, contents) => {
  contents.setWindowOpenHandler(whatAPageMayOpen);
  contents.on("will-navigate", (event, target) => {
    if (!isTheApps(target)) event.preventDefault();
  });
});

/*
 * Keep me signed in (D208, 2026-11-23). A sign-in the person asked to keep lives in a cookie with
 * an age, and Electron's default session keeps cookies like that on disk, under the user data
 * folder — which is how the next start opens on "Welcome back" and the PIN instead of the whole
 * sign-in. Chromium writes cookies out in batches, though, and a close that is not a clean one,
 * Windows ending the session or an installer ending the app, loses what the batch had not
 * written: a cookie set a moment before could be lost with it. So the kept sign-in's cookie is
 * written out the moment it changes. Its name is the server's (`routes/auth.py`, KEPT_COOKIE).
 */
const KEPT_COOKIE = "tgsell_kept";

function keepTheKeptSignInOnDisk() {
  session.defaultSession.cookies.on("changed", (_event, cookie) => {
    if (cookie.name !== KEPT_COOKIE) return;
    // Nothing is lost by a write that fails here but the batch Chromium makes anyway.
    session.defaultSession.cookies.flushStore().catch(() => {});
  });
}

app.setName("Saba Center");
app.setPath("userData", userDataDirectory());

let reopening = false;

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (quitting) {
      // Opened again while this one is still closing, its server finishing a task: it opens
      // again once this one has gone, rather than the click being lost.
      if (!reopening) {
        reopening = true;
        app.relaunch();
      }
      return;
    }
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  app.whenReady().then(async () => {
    keepTheKeptSignInOnDisk();
    showSplash();
    let port;
    try {
      port = await choosePort(userDataDirectory(), HOST);
      startBackend(port);
    } catch (error) {
      // Before any server: no port, or no data folder.
      if (!quitting) await whatNow({ kind: "other", error });
      return;
    }
    // Until the server answers, or the person stops waiting for it (A3).
    for (;;) {
      const ending = await waitForBackend(port);
      if (ending === null) break;
      if (quitting || (await whatNow(ending)) !== "wait") return;
    }
    trustedOrigin = `http://${HOST}:${port}`;
    createMainWindow(trustedOrigin);
  });
}

/*
 * Closing the app (D238). Everything that closes it comes here: Exit, the last window closing,
 * a start that failed, and Windows ending the session (below). The windows go at once, since
 * the person asked to exit; the quit itself waits for the server, which can take a few seconds
 * while a task finishes.
 *
 * The mark first: the next start reads it and gives whatever was running its attempt back
 * (`worker.STOP_ASKED_FILE`, review W2), as closing the app during an import is not the import
 * failing. Only while the server is still running: one that died by itself is a crash, and
 * must count. Then the server is asked to stop, and ended outright only if it has not
 * (`stop.cjs`).
 */
let stopping = false;
let serverStopped = false;

app.on("before-quit", (event) => {
  quitting = true;
  if (serverStopped || !backend || !isRunning(backend)) return;
  event.preventDefault();
  if (stopping) return;
  stopping = true;
  writeStopMark(path.join(userDataDirectory(), "data"));
  for (const window of BrowserWindow.getAllWindows()) window.hide();
  stopServer(backend, { host: HOST, port: backendPort }).finally(() => {
    serverStopped = true;
    app.quit();
  });
});

/*
 * Windows ending the session with the app open: a shutdown, a restart or a sign-out (D238).
 * Electron does not emit `before-quit` for that, so the mark was never written and a job running
 * when Windows Update restarted the PC counted as a crash. Every window hears it, and quitting
 * runs `before-quit` at once, which writes the mark before anything waits: once the session
 * ends, Windows may end this process at any moment. Not on `query-session-end`, when Windows only
 * asks: the session may still go on, and a mark left by a stop that never came would forgive
 * the next real crash.
 */
app.on("browser-window-created", (_event, window) => {
  window.on("session-end", () => {
    quitting = true;
    app.quit();
  });
});

app.on("window-all-closed", () => {
  app.quit();
});
