const { app, BrowserWindow, dialog } = require("electron");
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
        "TG Sell Automations could not start",
        `The bundled local service could not be launched.\n\n${error.message}`,
      );
      app.quit();
    }
  });
  backend.once("exit", (code) => {
    if (!quitting) {
      dialog.showErrorBox(
        "TG Sell Automations stopped",
        `The local service exited unexpectedly (code ${code ?? "unknown"}).`,
      );
      app.quit();
    }
  });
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
  mainWindow.once("ready-to-show", () => mainWindow.show());
  mainWindow.loadURL(url).catch((error) => {
    dialog.showErrorBox("TG Sell Automations could not open", error.message);
    app.quit();
  });
  mainWindow.on("close", (event) => {
    if (quitting) return;
    event.preventDefault();
    dialog
      .showMessageBox(mainWindow, {
        type: "question",
        buttons: ["Close Window", "Cancel"],
        defaultId: 1,
        cancelId: 1,
        title: "Exit TG Sell Automations?",
        message: "Are you sure you want to exit TG Sell Automations?",
        detail:
          "Background tasks and session monitoring will stop if the application exits. Do you wish to proceed?",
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

app.setName("TG Sell Automations");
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
    try {
      const port = await reservePort();
      startBackend(port);
      await waitForBackend(port);
      createMainWindow(`http://${HOST}:${port}`);
    } catch (error) {
      if (!quitting) {
        dialog.showErrorBox("TG Sell Automations could not start", error.message);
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
