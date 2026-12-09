/*
 * Closing the app: the mark, one stop, and a quit that goes through once the server has stopped
 * (`quit.cjs`).
 *
 *   node --test desktop/
 *
 * Run by `scripts/build_installer.py` before anything is wrapped. The app and its windows are
 * stand-ins that behave as Electron's do where it matters here: `app.quit()` emits `before-quit`
 * at once, and the app goes only when no handler prevented it.
 */
const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const test = require("node:test");

const { closeTheApp, exitQuestion, keyOnScreen } = require("./quit.cjs");

/** Electron's app, as far as quitting goes. */
class AnApp extends EventEmitter {
  constructor() {
    super();
    this.asked = 0;
    this.gone = false;
    this.relaunched = 0;
  }

  quit() {
    this.asked += 1;
    let prevented = false;
    this.emit("before-quit", { preventDefault: () => (prevented = true) });
    if (!prevented) this.gone = true;
  }

  relaunch() {
    this.relaunched += 1;
  }
}

class AWindow extends EventEmitter {
  constructor() {
    super();
    this.hidden = false;
  }

  hide() {
    this.hidden = true;
  }
}

/** A server's process as `stop.cjs` reads it: still running, or ended with `exitCode`. */
function aServer(exitCode = null) {
  return { exitCode, signalCode: null };
}

/**
 * The app wired with stand-ins. `stops` is every stop asked for; `finish()` ends the one under
 * way, or `fail()` makes it reject.
 */
function anApp({ server = aServer() } = {}) {
  const app = new AnApp();
  const windows = [];
  const BrowserWindow = { getAllWindows: () => windows };
  const said = { marks: 0, stops: [], order: [] };
  let finish = () => {};
  let fail = () => {};
  const closing = closeTheApp({
    app,
    BrowserWindow,
    server: () => server,
    markTheStop: () => {
      said.marks += 1;
      said.order.push("mark");
    },
    stopTheServer: (child) => {
      said.stops.push(child);
      said.order.push("stop");
      return new Promise((resolve, reject) => {
        finish = resolve;
        fail = reject;
      });
    },
  });
  /** A window as Electron makes one, which every window gets its `session-end` from. */
  function aWindow() {
    const window = new AWindow();
    windows.push(window);
    app.emit("browser-window-created", {}, window);
    return window;
  }
  return { app, closing, said, aWindow, finish: () => finish(), fail: (e) => fail(e) };
}

/** Let the promises the quit is waiting on settle. */
function settled() {
  return new Promise((resolve) => setImmediate(resolve));
}

// ------------------------------------------------------------------------------- a quit

test("a quit while the server runs marks the stop, hides the windows and stops it, first", () => {
  const { app, closing, said, aWindow } = anApp();
  const window = aWindow();

  closing.quit();

  assert.equal(closing.quitting, true);
  assert.equal(app.gone, false, "the app waits for its server");
  assert.deepEqual(said.order, ["mark", "stop"], "the mark before the stop");
  assert.equal(window.hidden, true, "the windows go at once");
});

test("a quit asked for again while the server stops waits for the same stop", async () => {
  const { app, said, aWindow } = anApp();
  aWindow();

  app.quit();
  app.quit();
  app.emit("window-all-closed");
  await settled();

  assert.equal(said.marks, 1);
  assert.equal(said.stops.length, 1);
  assert.equal(app.gone, false);
});

test("once the server has stopped the app quits, and that quit goes through", async () => {
  const { app, said, finish } = anApp();

  app.quit();
  finish();
  await settled();

  assert.equal(app.gone, true, "not a quit prevented for ever");
  assert.equal(app.asked, 2, "asked once by the person, once when the stop was over");
  assert.equal(said.stops.length, 1);
  assert.equal(said.marks, 1);
});

test("a stop that fails still lets the app quit", async () => {
  const { app, fail } = anApp();

  app.quit();
  fail(new Error("it could not be asked"));
  await settled();

  assert.equal(app.gone, true);
});

test("a server that died by itself is not marked: that was a crash, and must count", () => {
  const { app, said } = anApp({ server: aServer(1) });

  app.quit();

  assert.equal(app.gone, true);
  assert.equal(said.marks, 0);
  assert.deepEqual(said.stops, []);
});

test("with no server yet, the app quits at once", () => {
  const { app, said } = anApp({ server: null });

  app.quit();

  assert.equal(app.gone, true);
  assert.equal(said.marks, 0);
});

test("the last window closing quits the app", () => {
  const { app, said } = anApp();

  app.emit("window-all-closed");

  assert.equal(app.asked, 1);
  assert.equal(said.stops.length, 1, "through the same stop");
});

// -------------------------------------------------------------------- Windows ending the session

test("Windows ending the session marks the stop before anything is waited for", () => {
  const { app, closing, said, aWindow } = anApp();
  const window = aWindow();

  window.emit("session-end");

  // Nothing has been awaited: Windows may end the process from here on.
  assert.equal(closing.quitting, true);
  assert.deepEqual(said.order, ["mark", "stop"]);
  assert.equal(window.hidden, true);
  assert.equal(app.gone, false);
});

test("Windows only asking whether the session may end is not a stop", () => {
  const { said, aWindow } = anApp();
  const window = aWindow();

  window.emit("query-session-end", { preventDefault() {} });

  assert.equal(window.listenerCount("query-session-end"), 0);
  assert.equal(said.marks, 0);
});

// ------------------------------------------------------------------------- opened again

test("opened again while it runs, the app comes forward and is not started again", () => {
  const { app, closing } = anApp();
  let forward = 0;

  closing.openedAgain(() => (forward += 1));

  assert.equal(forward, 1);
  assert.equal(app.relaunched, 0);
});

test("opened again while it closes, it opens again once it has gone, once", () => {
  const { app, closing } = anApp();
  let forward = 0;
  closing.quit();

  closing.openedAgain(() => (forward += 1));
  closing.openedAgain(() => (forward += 1));

  assert.equal(app.relaunched, 1);
  assert.equal(forward, 0, "nothing is brought forward while it closes");
});

// ------------------------------------------------- a recovery key on screen (D244)

/** A page's `webContents`, answering the mark's question with `answer` (a value or a promise). */
function aPage(answer) {
  const asked = [];
  return {
    asked,
    executeJavaScript(code) {
      asked.push(code);
      return typeof answer === "function" ? answer() : Promise.resolve(answer);
    },
  };
}

test("Exit with a recovery key on screen says the key is not shown again; Cancel first", async () => {
  const page = aPage(true);

  const shown = await keyOnScreen(page);
  const question = exitQuestion(shown);

  assert.equal(shown, true);
  assert.deepEqual(page.asked, ["document.body.dataset.unsavedKey === '1'"]);
  assert.equal(question.type, "warning");
  assert.equal(question.message, "Your recovery key has not been saved.");
  assert.match(question.detail, /not shown again/);
  assert.match(question.detail, /next sign-in asks you to make a new one/);
  assert.deepEqual(question.buttons, ["Exit", "Cancel"]);
  assert.equal(question.buttons[question.defaultId], "Cancel");
  assert.equal(question.buttons[question.cancelId], "Cancel");
});

test("Exit with no key on screen asks as before", async () => {
  const question = exitQuestion(await keyOnScreen(aPage(false)));

  assert.equal(question.type, "question");
  assert.equal(question.message, "Exit Saba Center?");
  assert.equal(question.detail, "Background work stops until you open it again.");
  assert.equal(question.buttons[question.defaultId], "Cancel");
});

test("Exit is a plain button, never a Windows command link", () => {
  // Electron draws custom-named buttons as command links on Windows unless told not to: "Exit"
  // was a blue arrow in the middle of the box (2026-12-09).
  for (const keyShown of [false, true]) {
    assert.equal(exitQuestion(keyShown).noLink, true);
  }
});

test("a page that cannot be asked counts as no key, so the window can always be closed", async () => {
  const failing = aPage(() => Promise.reject(new Error("the page crashed")));
  const hung = aPage(() => new Promise(() => {}));

  assert.equal(await keyOnScreen(failing), false);
  assert.equal(await keyOnScreen(hung, 20), false);
  assert.equal(await keyOnScreen(undefined), false);
  assert.equal(await keyOnScreen(aPage("1")), false, "only the mark's own true counts");
});
