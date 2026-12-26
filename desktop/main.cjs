const { app, BrowserWindow, dialog, Menu, nativeTheme, session, shell } = require("electron");
const fs = require("node:fs");
const { spawn } = require("node:child_process");
const path = require("node:path");

// The port is the same at every start, so the page's address is, and what a person chose in
// the app is still chosen the next time it is opened (`port.cjs`).
const { choosePort } = require("./port.cjs");
// Closing the app asks its server to stop, and ends it outright only if it has not (`stop.cjs`);
// what a quit, Windows ending the session and a start while it closes each do (`quit.cjs`).
const { stopServer, writeStopMark } = require("./stop.cjs");
const { closeTheApp, exitQuestion, keyOnScreen } = require("./quit.cjs");
// The server started, waited for and asked about when it does not answer (`launch.cjs`).
const {
  afterItStopped,
  askHealth,
  askUntilChosen,
  bringForward,
  startServer,
  theStart,
  waitForServer,
} = require("./launch.cjs");
// What a page may open, where it may go and what it may use, and the debugger's switches the
// installed app takes off its command line (`guard.cjs`).
const {
  closeTheDebuggersDoor,
  isTheApps,
  mayGoToTheBrowser,
  whatAPageMayUse,
} = require("./guard.cjs");
// Page zoom on the keyboard, which went with the menu (`zoom.cjs`).
const { zoomFor } = require("./zoom.cjs");
// Saba Center updating itself: what the window asks its server and runs (2026-11-29).
const update = require("./update.cjs");
// The data folder, `%LOCALAPPDATA%\Saba Center`, and its move from the name it had
// (`datafolder.cjs`, 2026-11-29).
const { bothFoldersNotice, dataFolder, writeNote } = require("./datafolder.cjs");
// A start that does not finish says why and what can be done, and the server's console is kept
// in a file for it; the startup window says what it waits for (`startup.cjs`).
const {
  lastLines,
  openConsoleLog,
  splashLine,
  splashPage,
  whyItDidNotStart,
  writeDown,
} = require("./startup.cjs");

const HOST = "127.0.0.1";

/** This start's server: `{ child, ending }` (`launch.startServer`), or null before there is one. */
let backend = null;
let backendPort = null;
/** The file this start's server writes its console to: `openConsoleLog`'s `{ fd, file, error }`,
 *  whose `error` says why there is none. Null before the server is started. */
let backendConsole = null;
/** When the server was started, and whether it had no database yet: what the startup window
 *  says depends on both (`splashLine`). */
let backendStartedAt = 0;
let firstStart = false;
let mainWindow;
/** `http://127.0.0.1:<port>`, once the port is known. Until then no page is the app's. */
let trustedOrigin = null;

/** This start's data folder (`dataFolder`'s answer). Found once: the first look is the one that
 *  moves a folder left under the old name, before Electron or the server opens a file in it,
 *  and a second look would only find what the first one did. */
let dataFolderFound = null;

function userDataDirectory() {
  if (dataFolderFound === null) {
    const localAppData =
      process.env.LOCALAPPDATA ||
      path.join(path.dirname(app.getPath("appData")), "Local");
    dataFolderFound = dataFolder(localAppData);
    // A move, or a move that could not be made, is said in the window's own log.
    writeNote(dataFolderFound.folder, dataFolderFound.said);
  }
  return dataFolderFound.folder;
}

/**
 * Two folders that each hold a database, the new name's in use and the old name's left as it is
 * (`datafolder.cjs`, D253): until now that was said only in `desktop.log`, which nobody opens.
 * Said once, over the app's window when it is on screen, and remembered once the person has
 * closed it. Nothing waits for the answer, and nothing that goes wrong with it reaches the app:
 * the box is asked for in a turn of its own.
 */
function sayBothFoldersHoldData(window) {
  const notice = bothFoldersNotice(dataFolderFound);
  if (!notice) return;
  Promise.resolve()
    .then(() => dialog.showMessageBox(window, notice.box))
    .then(() => notice.remember())
    .catch(() => {});
}

/** The server's log folder (`settings.logs_dir`): `app.jsonl`, and the console's file beside it. */
function logsDirectory() {
  return path.join(userDataDirectory(), "data", "logs");
}

/** Wait until the server answers: null when it does, else how the wait ended
 *  (`launch.waitForServer`). */
function waitForBackend(port) {
  return waitForServer({
    ending: () => backend.ending,
    health: () => askHealth(HOST, port),
    // What it waits for, and after a while that it still is (A9).
    onWait: () => sayOnTheSplash(splashLine(Date.now() - backendStartedAt, { firstStart })),
  });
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
  backendConsole = consoleLog;
  backendPort = port;
  backendStartedAt = Date.now();
  firstStart = !fs.existsSync(path.join(dataDirectory, "app.db"));
  try {
    backend = startServer({
      spawn,
      executable: backendExecutable(),
      options: {
        cwd: userData,
        windowsHide: true,
        stdio: consoleLog.fd === null ? "ignore" : ["ignore", consoleLog.fd, consoleLog.fd],
        env: {
          ...process.env,
          TGSELL_DATA_DIR: dataDirectory,
          TGSELL_HOST: HOST,
          TGSELL_PORT: String(port),
          TGSELL_OPEN_BROWSER: "false",
          // This window is ours, with Windows' own frame and our own Exit (D237). Without this
          // the server took it for start.bat's Chromium window, found it by its title right
          // after sign-in and took its title bar off, and offered start.bat's parts that are
          // not here.
          TGSELL_WINDOW_SHELL: "electron",
        },
      },
      // While the app starts, the wait for the server says why. After that, it was in use.
      onExit: (code, signal) =>
        afterItStopped(
          { code, signal },
          {
            app,
            quitting: () => closing.quitting,
            open: () => Boolean(mainWindow),
            ask: sayWhyAndAsk,
          },
        ),
    });
  } finally {
    // The server has its own handle to the file now.
    if (consoleLog.fd !== null) fs.closeSync(consoleLog.fd);
  }
}

/**
 * A start that did not finish, or a server that stopped later: say why and what can be done
 * (`startup.cjs`), until the person chooses (`launch.askUntilChosen`). Resolves with "wait",
 * "again" or "close".
 */
function sayWhyAndAsk(ending) {
  const logs = logsDirectory();
  const executable = backendExecutable();
  const kept = backendConsole !== null && backendConsole.fd !== null;
  const words = whyItDidNotStart(ending, {
    executable,
    logs,
    lines: kept ? lastLines(backendConsole.file) : [],
    // A console that could not be kept is said so, not taken for a server that wrote nothing.
    notKept: backendConsole !== null && !kept ? backendConsole : null,
  });
  // On disk too, for a start that left nothing else there: one blocked before it ran, one
  // that failed before any server, one that never answered.
  writeDown(logs, ending, words, { executable });
  // While the app starts the question is the startup window's, which says it too, its mark
  // still: modal to that window, the question comes forward with it, from its taskbar button or
  // a second start. Once the app is open it is its window's.
  sayOnTheSplash(words.message, { still: true });
  return askUntilChosen(words, {
    dialog,
    shell,
    logs,
    parent: () => mainWindow || splashWindow,
  });
}

/*
 * The startup window (2026-11-13). The server takes a few seconds to come up, and until this
 * existed nothing at all was on screen in that time — a click that seemed to do nothing, so
 * people clicked again. Now the name and "Starting" appear at once, in the app's own colours
 * (light or dark, as Windows is set), and give way to the app the moment its window is ready.
 * Static HTML from a data URL: no script runs in it, nothing is fetched (`startup.cjs`).
 *
 * Since 2026-11-25 (install review, A9) it says what it waits for, and after a while that it
 * still is; and opening the app again while it starts brings it forward. A start that did not
 * finish is asked about over it, and it says so too, its mark still (`sayWhyAndAsk`).
 */
let splashWindow = null;
/** The page it shows now (`splashPage`). */
let splashSays = null;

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

/** Put `line` on the startup window, its mark moving or `still`, unless it shows that already.
 *  It runs no script, so a new line is a new page (`splashPage`). */
function sayOnTheSplash(line, { still = false } = {}) {
  if (!splashWindow || splashWindow.isDestroyed()) return;
  const page = splashPage(line, { still });
  if (page === splashSays) return;
  splashSays = page;
  // A page that cannot be shown leaves the window as it was; nothing waits on it.
  splashWindow.loadURL(page).catch(() => {});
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
    sayBothFoldersHoldData(mainWindow);
  });
  mainWindow.loadURL(url).catch((error) => {
    const words = { title: "Saba Center could not open", message: error.message, detail: "" };
    writeDown(logsDirectory(), { kind: "other", error }, words);
    dialog.showErrorBox(words.title, words.message);
    app.quit();
  });
  // One question at a time: the page is asked first, which can take a moment, and a second
  // click on the X meanwhile must not stack a second question on the first.
  let askingToExit = false;
  mainWindow.on("close", (event) => {
    if (closing.quitting) return;
    event.preventDefault();
    if (askingToExit) return;
    askingToExit = true;
    // A recovery key on screen is its only copy (D244): the page marks it, and Exit says so.
    const window = mainWindow;
    keyOnScreen(window.webContents)
      .then((keyShown) =>
        closing.quitting || window.isDestroyed()
          ? { response: 1 }
          : dialog.showMessageBox(window, exitQuestion(keyShown)),
      )
      .then(({ response }) => {
        if (response === 0) closing.quit();
      })
      .catch(() => {})
      .finally(() => {
        askingToExit = false;
      });
  });

  mainWindow.on("closed", () => {
    mainWindow = null;
  });
}

/*
 * What a page may open, and where it may go (2026-11-19).
 *
 * Until then every window a page asked for was refused. That kept other people's sites out of
 * this window, and it also made two of the app's own buttons do nothing at all in the
 * installed app: *API reference*, in Help and on the API keys page, asked for a window of its
 * own. (Neither does now: Help hands center's reference to the browser, below, and the API keys
 * page is the site's since 2026-11-23.)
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
 * there themselves. No page may hold another in a `<webview>`. The rules themselves are
 * `guard.cjs`'s, where a test runs them on addresses.
 */
function isOurs(target) {
  return isTheApps(trustedOrigin, target);
}

/** Somebody else's site, to the person's own browser: only as http or https. */
function handToTheBrowser(url) {
  if (!mayGoToTheBrowser(url)) return;
  // The browser not opening is nothing this app can mend; the click simply does nothing.
  shell.openExternal(url).catch(() => {});
}

function whatAPageMayOpen({ url }) {
  if (isOurs(url)) {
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
    if (!isOurs(target)) event.preventDefault();
  });
  contents.on("will-redirect", (event, target) => {
    if (isOurs(target)) return;
    event.preventDefault();
    handToTheBrowser(target);
  });
  contents.on("will-attach-webview", (event) => event.preventDefault());
  // Ctrl+Plus, Ctrl+Minus and Ctrl+0, as the menu's zoom roles did (`zoom.cjs`). The page does
  // not see a key the window has taken.
  contents.on("before-input-event", (event, input) => {
    const level = zoomFor(input, contents.getZoomLevel());
    if (level === null) return;
    event.preventDefault();
    contents.setZoomLevel(level);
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

// No debugger from outside: the installed app takes Chromium's remote-debugging switches off
// its command line before Electron reads them (`guard.closeTheDebuggersDoor`).
closeTheDebuggersDoor(app.commandLine, { packaged: app.isPackaged });
app.setName("Saba Center");
app.setPath("userData", userDataDirectory());
// The window is the program its shortcuts name (install review, installer A8). The installer
// gives the Start-menu and desktop shortcuts the Electron appId as their AppUserModelID, and
// Windows puts a running window under a taskbar pin by that ID: without it, Saba Center opened
// from a pin showed a second button beside it. It must equal `build.appId` in package.json,
// which electron-builder leaves out of the copy it packs. It keeps its old name (D116): the
// next installer finds the copy it replaces by a key made of it.
if (process.platform === "win32") app.setAppUserModelId("com.tgsell.automations");

/*
 * Closing the app (D238; `quit.cjs`): Exit, the last window closing, a start that failed, and
 * Windows ending the session all come to one quit, which writes the mark, hides the windows and
 * stops the server before the app goes.
 */
const closing = closeTheApp({
  app,
  BrowserWindow,
  server: () => backend && backend.child,
  markTheStop: () => writeStopMark(path.join(userDataDirectory(), "data")),
  stopTheServer: (child) => stopServer(child, { host: HOST, port: backendPort }),
});

/* The start (`launch.cjs`): until the server answers, or the person stops waiting for it (A3). */
const starting = theStart({
  app,
  quitting: () => closing.quitting,
  port: () => choosePort(userDataDirectory(), HOST),
  start: startBackend,
  wait: waitForBackend,
  ask: sayWhyAndAsk,
});

/* Saba Center updating itself (`update.cjs`, the owner, 2026-11-29): the update the server last
   said is ready, its SHA-256 checked here, and whether *Restart to update* asked for the new
   version to open. The server fetched and checked it; nothing here downloads. */
let readyUpdate = null;
let openAfterUpdate = false;

function watchForUpdates(port) {
  const isVerified = update.rememberingVerifier();
  const look = async () => {
    if (closing.quitting) return;
    const state = await update.askServer(HOST, port);
    readyUpdate = (await isVerified(state)) ? state : null;
    if (readyUpdate && readyUpdate.install === true) {
      openAfterUpdate = true;
      app.quit();
    }
  };
  const timer = setInterval(() => look().catch(() => {}), update.POLL_MS);
  if (typeof timer.unref === "function") timer.unref();
  look().catch(() => {});
}

// Once the server has stopped -- `quit.cjs` holds the quit until it has -- a ready update is
// installed: opening the new version after *Restart to update*, quietly when the app was closed.
app.on("quit", () => {
  if (readyUpdate) update.runInstaller(readyUpdate.path, { relaunch: openAfterUpdate });
});

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  // Opened again: while it closes it opens again once it has gone; while it starts the startup
  // window comes forward (A9), with a failed start's question if it holds one; once it is open,
  // its window does.
  app.on("second-instance", () =>
    closing.openedAgain(() =>
      bringForward({ mainWindow, splash: splashWindow }),
    ),
  );

  app.whenReady().then(async () => {
    // No menu (install review, startup A7). Electron's own was behind Alt, with Reload on Ctrl+R
    // and the developer tools on Ctrl+Shift+I, over the page that holds the signed-in session.
    // Copy and paste in a field are Chromium's own on Windows, and stay; the zoom keys are the
    // window's own (`before-input-event` above).
    Menu.setApplicationMenu(null);
    // What a page may use: the clipboard, at the app's own address (`guard.whatAPageMayUse`).
    session.defaultSession.setPermissionCheckHandler((_contents, permission, origin) =>
      whatAPageMayUse(trustedOrigin, permission, origin),
    );
    session.defaultSession.setPermissionRequestHandler((_contents, permission, answer, details) =>
      answer(whatAPageMayUse(trustedOrigin, permission, details.requestingUrl)),
    );
    keepTheKeptSignInOnDisk();
    showSplash();
    const port = await starting.run();
    if (port === null) return;
    trustedOrigin = `http://${HOST}:${port}`;
    createMainWindow(trustedOrigin);
    watchForUpdates(port);
  });
}
