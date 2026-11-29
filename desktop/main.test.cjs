/*
 * `main.cjs` itself, run against a stand-in for Electron: the window's own wiring of the port,
 * the start, the ask and the quit (`port.cjs`, `launch.cjs`, `quit.cjs`, `stop.cjs`,
 * `startup.cjs`), which until 2026-11-25 no test ran (install review, second pass); and since
 * then the debugger's switches taken off (`guard.cjs`), the zoom keys (`zoom.cjs`), and what
 * the window says when two folders each hold a database (`datafolder.cjs`, D253).
 *
 *   node --test desktop/
 *
 * Run by `scripts/build_installer.py` before anything is wrapped. Electron's modules are
 * stand-ins that behave as Electron's do where it matters here: `app.quit()` emits `before-quit`
 * at once and then closes every window, a window's `close` can be prevented, and a dialog
 * answers with the button the test chooses. The app is "packaged", with its resources in a
 * folder of the test's, so the server it starts is the test's own and never one a build staged.
 */
const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const fs = require("node:fs");
const Module = require("node:module");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const { BOTH_SAID, NAME, NAME_BEFORE, NOTES } = require("./datafolder.cjs");
const { BAND, FILE } = require("./port.cjs");
const { STOP_MARK } = require("./stop.cjs");

/** Electron, as far as `main.cjs` uses it. `answer(options)` is the button the person clicks. */
function anElectron(answer) {
  const windows = [];
  const asked = [];

  class App extends EventEmitter {
    constructor() {
      super();
      this.isPackaged = true;
      this.done = [];
      this.paths = {};
      // Started as `Saba Center.exe --remote-debugging-port=9222 --remote-debugging-pipe`.
      const switches = new Set(["remote-debugging-port", "remote-debugging-pipe"]);
      this.commandLine = {
        switches,
        removed: [],
        hasSwitch: (name) => switches.has(name),
        removeSwitch: (name) => {
          switches.delete(name);
          this.commandLine.removed.push({ name, beforeReady: !this.readyAsked });
        },
      };
    }

    setName(name) {
      this.name = name;
    }

    setPath(name, value) {
      this.paths[name] = value;
    }

    getPath(name) {
      return this.paths[name] || path.join(os.tmpdir(), "saba-center-electron", name);
    }

    setAppUserModelId(id) {
      this.appUserModelId = id;
    }

    requestSingleInstanceLock() {
      return true;
    }

    whenReady() {
      this.readyAsked = true;
      return Promise.resolve();
    }

    relaunch() {
      this.done.push("relaunch");
    }

    quit() {
      this.done.push("quit");
      if (prevented((event) => this.emit("before-quit", event))) return;
      for (const window of BrowserWindow.getAllWindows()) {
        if (prevented((event) => window.emit("close", event))) return;
      }
      for (const window of BrowserWindow.getAllWindows()) window.destroy();
      this.done.push("gone");
    }
  }

  const app = new App();

  /** A page's web contents, as far as the window's guards and its zoom use them. */
  class WebContents extends EventEmitter {
    constructor() {
      super();
      this.zoomLevel = 0;
    }

    setWindowOpenHandler(handler) {
      this.windowOpenHandler = handler;
    }

    getZoomLevel() {
      return this.zoomLevel;
    }

    setZoomLevel(level) {
      this.zoomLevel = level;
    }
  }

  class BrowserWindow extends EventEmitter {
    constructor(options) {
      super();
      this.options = options;
      this.visible = options.show !== false;
      this.destroyed = false;
      this.loaded = [];
      this.webContents = new WebContents();
      windows.push(this);
      app.emit("web-contents-created", {}, this.webContents);
      app.emit("browser-window-created", {}, this);
    }

    static getAllWindows() {
      return windows.filter((window) => !window.destroyed);
    }

    loadURL(url) {
      this.loaded.push(url);
      return Promise.resolve();
    }

    show() {
      this.visible = true;
    }

    hide() {
      this.visible = false;
    }

    focus() {
      this.focused = (this.focused || 0) + 1;
    }

    restore() {}

    isMinimized() {
      return false;
    }

    isDestroyed() {
      return this.destroyed;
    }

    close() {
      if (!prevented((event) => this.emit("close", event))) this.destroy();
    }

    destroy() {
      this.destroyed = true;
      this.emit("closed");
    }
  }

  const dialog = {
    async showMessageBox(...args) {
      const options = args[args.length - 1];
      asked.push({
        options,
        over: args.length === 2 ? args[0] : null,
        visible: windows.map((window) => window.visible),
      });
      const choice = answer(options);
      assert.ok(options.buttons.includes(choice), `${choice} among ${options.buttons}`);
      return { response: options.buttons.indexOf(choice) };
    },
    showErrorBox(title, content) {
      asked.push({ options: { title, message: content } });
    },
  };

  return {
    app,
    BrowserWindow,
    dialog,
    Menu: { setApplicationMenu() {} },
    nativeTheme: { shouldUseDarkColors: false },
    session: {
      defaultSession: {
        setPermissionCheckHandler() {},
        setPermissionRequestHandler() {},
        cookies: { on() {}, flushStore: async () => {} },
      },
    },
    shell: { openPath: async () => "", openExternal: async () => {} },
    // What the test reads back.
    windows,
    asked,
  };
}

/** Run `fire(event)` with an Electron-like event, and say whether a handler prevented it. */
function prevented(fire) {
  let stopped = false;
  fire({ preventDefault: () => (stopped = true) });
  return stopped;
}

/**
 * `main.cjs`, loaded afresh with `electron` as the stand-in and the PC's folders as the test's:
 * `%LOCALAPPDATA%` (`local`, when the test has made it) and the packaged app's resources.
 * Returns where they are.
 */
function openTheApp(electron, { backend, local: given } = {}) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "saba-center-main-"));
  const local = given || path.join(home, "Local");
  const resources = path.join(home, "resources");
  fs.mkdirSync(path.join(resources, "backend"), { recursive: true });
  if (backend) {
    const name = process.platform === "win32" ? "tgsell-backend.exe" : "tgsell-backend";
    fs.writeFileSync(path.join(resources, "backend", name), backend, { mode: 0o755 });
  }
  const kept = { LOCALAPPDATA: process.env.LOCALAPPDATA, resourcesPath: process.resourcesPath };
  process.env.LOCALAPPDATA = local;
  process.resourcesPath = resources;
  const load = Module._load;
  Module._load = function (request, ...rest) {
    return request === "electron" ? electron : load.call(this, request, ...rest);
  };
  try {
    delete require.cache[require.resolve("./main.cjs")];
    require("./main.cjs");
  } finally {
    Module._load = load;
  }
  return {
    data: path.join(local, "Saba Center", "data"),
    folder: path.join(local, "Saba Center"),
    put() {
      if (kept.LOCALAPPDATA === undefined) delete process.env.LOCALAPPDATA;
      else process.env.LOCALAPPDATA = kept.LOCALAPPDATA;
      process.resourcesPath = kept.resourcesPath;
    },
  };
}

/** Until `ready()` says so. */
async function until(ready, withinMs = 20_000) {
  const deadline = Date.now() + withinMs;
  while (!ready()) {
    if (Date.now() > deadline) throw new Error("waited too long");
    await new Promise((resolve) => setTimeout(resolve, 20));
  }
}

// ------------------------------------------------------------------- no debugger from outside

test("the installed app takes the debugger's switches off before Electron reads them", async () => {
  const electron = anElectron(() => "Close");

  const opened = openTheApp(electron);
  try {
    await until(() => electron.app.done.includes("gone"));

    // Electron reads them as its message loop starts, after the script's own first run, which
    // ends by asking to be told when the app is ready.
    assert.deepEqual(electron.app.commandLine.removed, [
      { name: "remote-debugging-port", beforeReady: true },
      { name: "remote-debugging-pipe", beforeReady: true },
    ]);
    assert.equal(electron.app.commandLine.switches.size, 0);
  } finally {
    opened.put();
  }
});

// ------------------------------------------------------------------- a server not there

test("a server that is not there: the window says a part is missing, and Close quits at once", async () => {
  const electron = anElectron((options) => {
    assert.equal(options.title, "Saba Center could not start");
    // Opened again while it is asked: the startup window comes forward, and the question with it.
    electron.app.emit("second-instance", {}, [], "");
    return "Close";
  });

  const opened = openTheApp(electron);
  try {
    await until(() => electron.app.done.includes("gone"));

    const [question] = electron.asked;
    assert.equal(electron.asked.length, 1);
    assert.equal(question.options.message, "Part of Saba Center is missing.");
    assert.match(question.options.detail, /resources[\\/]backend[\\/]tgsell-backend/);
    const [splash] = electron.windows;
    assert.equal(question.over, splash, "the question is the startup window's, modal to it");
    assert.deepEqual(question.visible, [true], "which stays on screen under it");
    assert.equal(splash.focused, 1, "a second start brought it forward, with the question");
    const page = decodeURIComponent(splash.loaded.at(-1));
    assert.ok(page.includes('<div class="line">Part of Saba Center is missing.</div>'));
    assert.ok(page.includes('class="mark"'), "its mark still");
    assert.deepEqual(electron.app.done, ["quit", "gone"], "nothing to stop, so nothing waited for");
    assert.equal(fs.existsSync(path.join(opened.data, STOP_MARK)), false, "no stop to mark");
    const port = Number(fs.readFileSync(path.join(opened.folder, FILE), "utf8"));
    assert.ok(port >= BAND.first && port <= BAND.last, `port ${port}`);
    assert.ok(fs.existsSync(path.join(opened.data, "logs", "backend-console.log")));
    // The server never ran and its console is empty: what the window said is on disk anyway.
    const written = fs.readFileSync(path.join(opened.data, "logs", "desktop.log"), "utf8");
    assert.match(written, /^\d{4}-\d\d-\d\dT[\d:.]+Z launch ENOENT .*resources[\\/]backend[\\/]tgsell-backend/);
    assert.ok(written.includes("\n  Part of Saba Center is missing.\n"));
  } finally {
    opened.put();
  }
});

// ------------------------------------------------------------- a server that answers

/** A server as the window starts one: it answers its health, and stops when the window asks
 *  as `stop.cjs` does, writing down what it was started with and that it was asked. */
const A_SERVER = `#!${process.execPath}
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const said = path.join(process.env.TGSELL_DATA_DIR, "stand-in.json");
const write = (more) => fs.writeFileSync(said, JSON.stringify({
  pid: process.pid,
  cwd: process.cwd(),
  env: {
    TGSELL_DATA_DIR: process.env.TGSELL_DATA_DIR,
    TGSELL_HOST: process.env.TGSELL_HOST,
    TGSELL_PORT: process.env.TGSELL_PORT,
    TGSELL_OPEN_BROWSER: process.env.TGSELL_OPEN_BROWSER,
    TGSELL_WINDOW_SHELL: process.env.TGSELL_WINDOW_SHELL,
  },
  ...more,
}));
write({ asked: false });
http.createServer((request, response) => {
  if (request.url === "/api/v1/health") return void response.writeHead(200).end("{}");
  const asked = request.method === "POST" && request.url === "/api/v1/system/shutdown" &&
    request.headers["x-requested-with"] === "tg-sell";
  if (!asked) return void response.writeHead(403).end();
  write({ asked: true });
  response.writeHead(200).end('{"ok":true}');
  setTimeout(() => process.exit(0), 100);
}).listen(Number(process.env.TGSELL_PORT), process.env.TGSELL_HOST);
`;

test(
  "a server that answers opens the window at its port; Exit marks the stop and waits for it",
  { skip: process.platform === "win32" && "a script is not a program Windows runs by its name" },
  async () => {
    const electron = anElectron((options) => {
      assert.equal(options.title, "Exit Saba Center?");
      return "Exit";
    });

    const opened = openTheApp(electron, { backend: A_SERVER });
    let server = null;
    try {
      const said = path.join(opened.data, "stand-in.json");
      await until(() => electron.windows.length === 2 && electron.windows[1].loaded.length > 0);
      server = JSON.parse(fs.readFileSync(said, "utf8"));

      const [splash, window] = electron.windows;
      const port = Number(fs.readFileSync(path.join(opened.folder, FILE), "utf8"));
      assert.deepEqual(window.loaded, [`http://127.0.0.1:${port}`]);
      assert.ok(splash.loaded.every((url) => url.startsWith("data:text/html")));
      assert.deepEqual(server.env, {
        TGSELL_DATA_DIR: opened.data,
        TGSELL_HOST: "127.0.0.1",
        TGSELL_PORT: String(port),
        TGSELL_OPEN_BROWSER: "false",
        TGSELL_WINDOW_SHELL: "electron",
      });
      assert.equal(server.cwd, opened.folder);
      assert.deepEqual(electron.asked, [], "a start that finished asks nothing");

      // The person closes the window and chooses Exit.
      window.close();
      await until(() => electron.app.done.includes("gone"));

      assert.equal(electron.asked.length, 1);
      assert.ok(fs.existsSync(path.join(opened.data, STOP_MARK)), "the stop is marked");
      assert.equal(JSON.parse(fs.readFileSync(said, "utf8")).asked, true, "the server was asked");
      assert.deepEqual(electron.app.done, ["quit", "quit", "gone"]);
    } finally {
      if (server) {
        try {
          process.kill(server.pid);
        } catch {
          // Gone already, as it should be.
        }
      }
      opened.put();
    }
  },
);

test(
  "the app's page zooms on the keyboard, though the window has no menu",
  { skip: process.platform === "win32" && "a script is not a program Windows runs by its name" },
  async () => {
    const electron = anElectron(() => "Exit");

    const opened = openTheApp(electron, { backend: A_SERVER });
    let server = null;
    try {
      await until(() => electron.windows.length === 2 && electron.windows[1].loaded.length > 0);
      server = JSON.parse(fs.readFileSync(path.join(opened.data, "stand-in.json"), "utf8"));
      const page = electron.windows[1].webContents;
      const press = (key, code = "") =>
        prevented((event) =>
          page.emit("before-input-event", event, {
            type: "keyDown",
            key,
            code,
            control: true,
            alt: false,
            meta: false,
            shift: false,
          }),
        );

      assert.equal(press("="), true, "the window takes Ctrl+Plus");
      assert.equal(press("="), true);
      assert.equal(page.zoomLevel, 1);
      assert.equal(press("-"), true);
      assert.equal(page.zoomLevel, 0.5);
      assert.equal(press("0", "Digit0"), true);
      assert.equal(page.zoomLevel, 0);
      // Any other key is the page's, Reload's old one among them.
      assert.equal(press("c"), false);
      assert.equal(press("r"), false);
      assert.equal(page.zoomLevel, 0);

      electron.windows[1].close();
      await until(() => electron.app.done.includes("gone"));
    } finally {
      if (server) {
        try {
          process.kill(server.pid);
        } catch {
          // Gone already, as it should be.
        }
      }
      opened.put();
    }
  },
);

// ----------------------------------------------- two folders that each hold a database

test(
  "two folders that each hold a database: the app opens, and then says so once, over its window",
  { skip: process.platform === "win32" && "a script is not a program Windows runs by its name" },
  async () => {
    // A PC put back on an older version, or a second copy still on one, begins a database
    // under the old name beside the one the app has under the new.
    const home = fs.mkdtempSync(path.join(os.tmpdir(), "saba-center-main-both-"));
    const local = path.join(home, "Local");
    const inUse = path.join(local, NAME);
    const leftAsItIs = path.join(local, NAME_BEFORE);
    for (const folder of [inUse, leftAsItIs]) {
      fs.mkdirSync(path.join(folder, "data"), { recursive: true });
      fs.writeFileSync(path.join(folder, "data", "app.db"), `the database in ${folder}`);
    }
    const answers = (options) => (options.buttons.includes("OK") ? "OK" : "Exit");

    /** One start of the app on that PC, as far as its page being ready, and then its Exit. */
    const aStart = async (whenThePageIsReady) => {
      const electron = anElectron(answers);
      const opened = openTheApp(electron, { backend: A_SERVER, local });
      let server = null;
      try {
        await until(() => electron.windows.length === 2 && electron.windows[1].loaded.length > 0);
        server = JSON.parse(fs.readFileSync(path.join(opened.data, "stand-in.json"), "utf8"));
        const [, window] = electron.windows;
        assert.equal(server.env.TGSELL_DATA_DIR, path.join(inUse, "data"), "the new name's is the app's");
        assert.deepEqual(electron.asked, [], "the start waited for nobody's answer");
        // The page is ready: the window comes on screen, and only then is anything said.
        window.emit("ready-to-show");
        await whenThePageIsReady(electron, window);
        window.close();
        await until(() => electron.app.done.includes("gone"));
      } finally {
        if (server) {
          try {
            process.kill(server.pid);
          } catch {
            // Gone already, as it should be.
          }
        }
        opened.put();
      }
    };

    await aStart(async (electron, window) => {
      await until(() => fs.existsSync(path.join(inUse, BOTH_SAID)));
      const [said] = electron.asked;
      assert.equal(electron.asked.length, 1);
      assert.equal(said.over, window, "over the app's own window");
      assert.equal(window.visible, true, "which is on screen under it");
      assert.equal(said.options.message, "Two folders on this PC hold Saba Center data.");
      assert.ok(said.options.detail.includes(`${inUse}\n`), "the folder in use, by its path");
      assert.ok(said.options.detail.includes(`${leftAsItIs}\n`), "and the one left as it is");
    });

    assert.ok(fs.readFileSync(path.join(inUse, BOTH_SAID), "utf8").endsWith(` ${leftAsItIs}\n`));
    assert.equal(
      fs.readFileSync(path.join(leftAsItIs, "data", "app.db"), "utf8"),
      `the database in ${leftAsItIs}`,
      "the folder not in use is exactly as it was",
    );
    // And in the window's own log, as it was before there was anything on screen.
    assert.match(
      fs.readFileSync(path.join(inUse, "data", "logs", NOTES), "utf8"),
      /data folder: .* holds the database; .* is there too and is left as it is/,
    );

    // The next start finds the same two folders, and the person has been told.
    await aStart(async (electron) => {
      await new Promise((resolve) => setImmediate(resolve));
      assert.deepEqual(electron.asked, [], "said once, not at every start");
    });
  },
);

// ------------------------------------------------------- a console that could not be kept

/** A server that ends as soon as it starts, saying something nobody keeps. */
const ENDS_AT_ONCE = `#!${process.execPath}
console.error("Traceback: it broke");
process.exit(3);
`;

test(
  "a console that could not be kept is said so, with why, not as a server that wrote nothing",
  { skip: process.platform === "win32" && "a script is not a program Windows runs by its name" },
  async () => {
    const electron = anElectron(() => "Close");
    // The console's file is a folder, and so is the one before it, with something in it: the
    // file can neither be moved aside nor opened.
    const home = fs.mkdtempSync(path.join(os.tmpdir(), "saba-center-main-logs-"));
    const local = path.join(home, "Local");
    const logs = path.join(local, "Saba Center", "data", "logs");
    fs.mkdirSync(path.join(logs, "backend-console.log"), { recursive: true });
    fs.mkdirSync(path.join(logs, "backend-console.log.1", "kept"), { recursive: true });
    const kept = process.env.LOCALAPPDATA;

    const opened = openTheApp(electron, { backend: ENDS_AT_ONCE, local });
    try {
      await until(() => electron.app.done.includes("gone"));

      const [question] = electron.asked;
      assert.equal(question.options.message, "Saba Center's local service stopped while it was starting.");
      assert.match(question.options.detail, /^It ended with code 3\.\n\n/);
      assert.match(
        question.options.detail,
        /What it wrote could not be kept, so none of it is shown here: .*backend-console\.log could not be written \(E[A-Z]+\)\./,
      );
      assert.doesNotMatch(question.options.detail, /wrote nothing|antivirus/);
    } finally {
      opened.put();
      assert.equal(process.env.LOCALAPPDATA, kept);
    }
  },
);
