const { app, BrowserWindow, dialog, nativeTheme } = require("electron");
const fs = require("node:fs");
const { spawn } = require("node:child_process");
const http = require("node:http");
const net = require("node:net");
const path = require("node:path");

const HOST = "127.0.0.1";
const STARTUP_TIMEOUT_MS = 120_000;

let backend;
let mainWindow;
let quitting = false;

function userDataDirectory() {
  const localAppData =
    process.env.LOCALAPPDATA ||
    path.join(path.dirname(app.getPath("appData")), "Local");
  return path.join(localAppData, "TG Sell Automations");
}

function reservePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once("error", reject);
    server.listen(0, HOST, () => {
      const address = server.address();
      server.close((error) => {
        if (error) reject(error);
        else resolve(address.port);
      });
    });
  });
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

async function waitForBackend(port) {
  const deadline = Date.now() + STARTUP_TIMEOUT_MS;
  while (Date.now() < deadline) {
    if (backend.exitCode !== null) {
      throw new Error(`The local service exited during startup (code ${backend.exitCode}).`);
    }
    if (await isHealthy(port)) return;
    await new Promise((resolve) => setTimeout(resolve, 400));
  }
  throw new Error("The local service did not become ready within two minutes.");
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

  backend = spawn(backendExecutable(), [], {
    cwd: userData,
    windowsHide: true,
    stdio: "ignore",
    env: {
      ...process.env,
      TGSELL_DATA_DIR: dataDirectory,
      TGSELL_HOST: HOST,
      TGSELL_PORT: String(port),
      TGSELL_OPEN_BROWSER: "false",
    },
  });

  backend.once("error", (error) => {
    if (!quitting) {
      dialog.showErrorBox(
        "Saba Center could not start",
        `The bundled local service could not be launched.\n\n${error.message}`,
      );
      app.quit();
    }
  });
  backend.once("exit", (code) => {
    if (!quitting) {
      dialog.showErrorBox(
        "Saba Center stopped",
        `The local service exited unexpectedly (code ${code ?? "unknown"}).`,
      );
      app.quit();
    }
  });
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

  const trustedOrigin = new URL(url).origin;
  mainWindow.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  mainWindow.webContents.on("will-navigate", (event, target) => {
    if (new URL(target).origin !== trustedOrigin) event.preventDefault();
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

app.setName("Saba Center");
app.setPath("userData", userDataDirectory());

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  app.whenReady().then(async () => {
    showSplash();
    try {
      const port = await reservePort();
      startBackend(port);
      await waitForBackend(port);
      createMainWindow(`http://${HOST}:${port}`);
    } catch (error) {
      closeSplash();
      if (!quitting) {
        dialog.showErrorBox("Saba Center could not start", error.message);
        app.quit();
      }
    }
  });
}

app.on("before-quit", () => {
  quitting = true;
  if (backend && backend.exitCode === null) {
    // The window was closed on purpose, and the server is about to be ended outright: on
    // Windows `kill()` is not a signal it can hear, so it cannot say this for itself. The
    // next start reads the mark and gives whatever was running its attempt back
    // (`worker.STOP_ASKED_FILE`, review W2) — closing the app during an import is not the
    // import failing. Only when the server is still alive: one that died by itself is a
    // crash, and must count.
    try {
      fs.writeFileSync(
        path.join(userDataDirectory(), "data", "worker.stop-asked"),
        new Date().toISOString(),
      );
    } catch {
      // Without the mark the interrupted attempt is counted. Nothing else depends on it.
    }
    backend.kill();
  }
});

app.on("window-all-closed", () => {
  app.quit();
});
