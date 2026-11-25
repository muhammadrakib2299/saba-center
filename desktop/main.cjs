const { app, BrowserWindow, dialog, Menu, nativeTheme, session, shell } = require("electron");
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
// in a file for it; the startup window says what it waits for (`startup.cjs`).
const {
  CONSOLE_LOG,
  lastLines,
  openConsoleLog,
  splashLine,
  splashPage,
  whyItDidNotStart,
} = require("./startup.cjs");

const HOST = "127.0.0.1";
const STARTUP_TIMEOUT_MS = 120_000;

let backend;
let backendPort = null;
/** How the server ended, once it has: `{ kind: "launch", error }` when it could not be started at
 *  all, `{ kind: "exit", code, signal }` when it stopped. Null while it runs. */
let backendEnded = null;
/** The file this start's server writes its console to, or null when there is none. */
let backendConsole = null;
/** When the server was started, and whether it had no database yet: what the startup window
 *  says depends on both (`splashLine`). */
let backendStartedAt = 0;
let firstStart = false;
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
    // What it waits for, and after a while that it still is (A9).
    sayOnTheSplash(splashLine(Date.now() - backendStartedAt, { firstStart }));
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
  backendStartedAt = Date.now();
  firstStart = !fs.existsSync(path.join(dataDirectory, "app.db"));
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
  asking = true;
  const choice = await sayWhyAndAsk(ending).finally(() => {
    asking = false;
  });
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
 * Static HTML from a data URL: no script runs in it, nothing is fetched (`startup.cjs`).
 *
 * Since 2026-11-25 (install review, A9) it says what it waits for, and after a while that it
 * still is; and opening the app again while it starts brings it forward.
 */
let splashWindow = null;
/** What it says now. */
let splashSays = null;
/** A failed start is being asked about: the window is hidden for the question, and stays so. */
let asking = false;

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
      devTools: !app.isPackaged,
      javascript: false,
    },
  });
  splashWindow.on("closed", () => {
    splashWindow = null;
    splashSays = null;
  });
  sayOnTheSplash(splashLine(0));
}

/** Put `line` on the startup window, unless it says that already. It runs no script, so a new
 *  line is a new page (`splashPage`). */
function sayOnTheSplash(line) {
  if (!splashWindow || splashWindow.isDestroyed() || line === splashSays) return;
  splashSays = line;
  // A page that cannot be shown leaves the window as it was; nothing waits on it.
  splashWindow.loadURL(splashPage(line)).catch(() => {});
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
      // The developer tools open over the page that holds the signed-in session, so the
      // installed app has none; run from its source (`npm start`) it keeps them.
      devTools: !app.isPackaged,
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
 *
 * Since 2026-11-25 (install review, startup A7) a redirect is held to the same rule as a link.
 * Only a link was, and a page of the app's that its server sent elsewhere was followed: on a PC
 * *API reference* is center.sabamobela.com's (D219), and it opened in a window of the app's,
 * where nobody is signed in. A redirect away from the app's address is refused now, and its
 * address handed to the browser as a link's would be; the screens open center's reference
 * there themselves. No page may hold another in a `<webview>`.
 */
function isTheApps(target) {
  if (trustedOrigin === null) return false;
  try {
    return new URL(target).origin === trustedOrigin;
  } catch {
    return false;
  }
}

/** Somebody else's site, to the person's own browser: only as http or https. */
function handToTheBrowser(url) {
  let protocol = "";
  try {
    protocol = new URL(url).protocol;
  } catch {
    // Not an address at all: nothing is opened.
  }
  if (protocol === "https:" || protocol === "http:") {
    // The browser not opening is nothing this app can mend; the click simply does nothing.
    shell.openExternal(url).catch(() => {});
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
        webPreferences: {
          contextIsolation: true,
          nodeIntegration: false,
          sandbox: true,
          devTools: !app.isPackaged,
        },
      },
    };
  }
  handToTheBrowser(url);
  return { action: "deny" };
}

app.on("web-contents-created", (_event, contents) => {
  contents.setWindowOpenHandler(whatAPageMayOpen);
  contents.on("will-navigate", (event, target) => {
    if (!isTheApps(target)) event.preventDefault();
  });
  contents.on("will-redirect", (event, target) => {
    if (isTheApps(target)) return;
    event.preventDefault();
    handToTheBrowser(target);
  });
  contents.on("will-attach-webview", (event) => event.preventDefault());
});

/*
 * What a page may use (2026-11-25, install review, installer A12). Electron says yes to every
 * permission a page asks for unless it is told otherwise: the camera and the microphone, the
 * PC's location, notifications. The app's pages use one, to write to the clipboard, which
 * every copy button does (`navigator.clipboard.writeText`, the recovery key's among them). That
 * is all they are given, and only at the app's own address. A page mostly looks a permission
 * up before it asks, and goes ahead without asking when the answer is yes, so the look (a
 * check) and the asking (a request) are answered alike.
 */
function whatAPageMayUse(permission, address) {
  return permission === "clipboard-sanitized-write" && isTheApps(address);
}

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
// The window is the program its shortcuts name (install review, installer A8). The installer
// gives the Start-menu and desktop shortcuts the Electron appId as their AppUserModelID, and
// Windows puts a running window under a taskbar pin by that ID: without it, Saba Center opened
// from a pin showed a second button beside it. It must equal `build.appId` in package.json,
// which electron-builder leaves out of the copy it packs. It keeps its old name (D116): the
// next installer finds the copy it replaces by a key made of it.
if (process.platform === "win32") app.setAppUserModelId("com.tgsell.automations");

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
    } else if (splashWindow && !splashWindow.isDestroyed() && !asking) {
      // Opened again while it starts: the startup window comes forward, where nothing did, and
      // the second click looked as lost as the first (A9).
      if (splashWindow.isMinimized()) splashWindow.restore();
      splashWindow.show();
      splashWindow.focus();
    }
  });

  app.whenReady().then(async () => {
    // No menu (install review, startup A7). Electron's own was behind Alt, with Reload on Ctrl+R
    // and the developer tools on Ctrl+Shift+I, over the page that holds the signed-in session.
    // Copy and paste in a field are Chromium's own on Windows, and stay.
    Menu.setApplicationMenu(null);
    session.defaultSession.setPermissionCheckHandler((_contents, permission, origin) =>
      whatAPageMayUse(permission, origin),
    );
    session.defaultSession.setPermissionRequestHandler((_contents, permission, answer, details) =>
      answer(whatAPageMayUse(permission, details.requestingUrl)),
    );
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
