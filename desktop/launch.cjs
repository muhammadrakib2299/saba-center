/*
 * The app's start, as the window runs it: its server started, waited for, and asked about when
 * it does not answer (install review, startup A3 and A9; D239).
 *
 * 1. The server is started. Most of what keeps Windows from starting a program is thrown by
 *    `spawn` rather than said as an event: a file an antivirus holds is `spawn UNKNOWN`, or
 *    EPERM. A file that is not there is said as an `error` event, with no pid: it never ran,
 *    and its exit code is below 0, so a quit does not wait for it (`quit.cjs`).
 * 2. The window waits until the server answers `/api/v1/health`, and while it waits says on the
 *    startup window what it waits for. The wait ends with an answer, with the server ending,
 *    with fifteen seconds of answers that are errors, or after two minutes.
 * 3. A wait that did not end with an answer is said, and the person chooses: *Keep waiting*
 *    (only after two minutes, when the server is still running) waits again; *Try again* starts
 *    the app afresh once this one has quit; *Close* quits. Esc and closing the box are *Close*,
 *    except where *Keep waiting* is offered: a server that may be updating its data is not
 *    stopped by a key. *Open log folder* opens it and asks again. The question is the startup
 *    window's, which stays on screen under it: closed, it would be the last window, and the app
 *    would quit under the question (`window-all-closed`); hidden, as it was until the second
 *    pass, the question stood alone, and could sit behind other windows with nothing to bring it
 *    back.
 * 4. Opened again while it starts, the startup window comes forward, and with it a question it
 *    holds; once the app is open, its window does.
 *
 * What is said is `startup.cjs`'s. Until 2026-11-25 this was in `main.cjs`, where only its text
 * could be read by a test (install review, second pass). No Electron in here, so `node --test`
 * can hold it (`launch.test.cjs`): `spawn`, the dialog, the app and the windows are handed in.
 */
const fs = require("node:fs");
const http = require("node:http");

/** How long the server is given to answer before the person is asked. */
const STARTUP_TIMEOUT_MS = 120_000;

/** How often it is asked while it starts. */
const ASK_EVERY_MS = 400;

/** How long a server may answer with an error, one answer after another, before the wait ends.
 *  One that answers is listening, so its start is over: waiting longer will not mend it. */
const ERRORS_FOR_MS = 15_000;

/** A window that is there to show, hide or put a dialog over. */
function alive(window) {
  return Boolean(window) && !window.isDestroyed();
}

/**
 * What the server at `host`:`port` answers to `/api/v1/health`: its status, 200 when it is
 * healthy, or null when nothing answers. Never rejects. An answer is told apart from none
 * (second pass): a server whose health fails, a database locked or damaged, was waited on for
 * two minutes and then said as one that had not answered.
 */
function askHealth(host, port) {
  return new Promise((resolve) => {
    const request = http.get(
      { host, port, path: "/api/v1/health", timeout: 1_000 },
      (response) => {
        response.resume();
        resolve(response.statusCode);
      },
    );
    request.once("timeout", () => request.destroy());
    request.once("error", () => resolve(null));
  });
}

/**
 * Start the server: `spawn(executable, [], options)`. Never throws. Returns `{ child, ending }`:
 * `child` is the process, or null when it could not be started at all, and `ending` is null
 * while it runs, then how it ended:
 *
 *   { kind: "launch", error }       it could not be started at all
 *   { kind: "exit", code, signal }  it stopped
 *
 * `onExit(code, signal)` is told when a server that ran stops.
 */
function startServer({ spawn, executable, options, onExit = () => {} }) {
  const started = { child: null, ending: null };
  let child;
  try {
    child = spawn(executable, [], options);
  } catch (error) {
    started.ending = { kind: "launch", error };
    return started;
  }
  started.child = child;
  child.on("error", (error) => {
    // A file that is not there is said this way, with no pid: it never ran. An error from a
    // server that runs (a signal it could not be sent) is not its end.
    if (child.pid === undefined) started.ending ??= { kind: "launch", error };
  });
  child.once("exit", (code, signal) => {
    started.ending ??= { kind: "exit", code, signal };
    onExit(code, signal);
  });
  return started;
}

/**
 * Wait until `health()` (`askHealth`) is 200, while `ending()` is null. Resolves with null once
 * it is, else with how the wait ended: the server's ending; `{ kind: "unhealthy", status }`
 * once it has answered with an error for `ERRORS_FOR_MS`, with `lately: true` too when the wait
 * ended before that, the errors only just begun; or `{ kind: "timeout" }` after `withinMs` with
 * no answer. `onWait()` is
 * told before each pause, for the startup window to say what it waits for. `sleep` and `now`
 * are replaced only by the tests.
 */
async function waitForServer({
  ending,
  health,
  withinMs = STARTUP_TIMEOUT_MS,
  onWait = () => {},
  sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
  now = Date.now,
}) {
  const deadline = now() + withinMs;
  let failingSince = null;
  for (;;) {
    const ended = ending();
    if (ended !== null) return ended;
    const status = await health();
    if (status === 200) return null;
    if (status === null) {
      failingSince = null;
    } else {
      failingSince ??= now();
      if (now() - failingSince >= ERRORS_FOR_MS) return { kind: "unhealthy", status };
    }
    if (now() >= deadline) {
      return status === null ? { kind: "timeout" } : { kind: "unhealthy", status, lately: true };
    }
    onWait();
    await sleep(ASK_EVERY_MS);
  }
}

/**
 * Ask what `words` say (`startup.whyItDidNotStart`), over `parent()`, the window it belongs to:
 * the app's once it is open, the startup window while it starts. Asked over a window, it is
 * modal to it, so the window's taskbar button and a second start bring the question forward with
 * it. With none it stands alone. *Open log folder* opens `logs` and asks again. Resolves with
 * "wait", "again" or "close".
 */
async function askUntilChosen(words, { dialog, shell, logs, parent = () => null }) {
  // Where waiting is offered the server is still running, most likely still updating its data
  // before it listens, and Try again and Close stop it where it is. So Esc and closing the box
  // keep waiting there (second pass); elsewhere they close.
  const waiting = words.choices.includes("wait");
  const options = {
    type: words.type,
    title: words.title,
    message: words.message,
    detail: words.detail,
    buttons: words.buttons,
    defaultId: words.choices.indexOf(waiting ? "wait" : "again"),
    cancelId: words.choices.indexOf(waiting ? "wait" : "close"),
    noLink: true,
  };
  for (;;) {
    const window = parent();
    const { response } = alive(window)
      ? await dialog.showMessageBox(window, options)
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
 *  stops the server first, if it is still running (`quit.cjs`). */
function doAsChosen(app, choice) {
  if (choice === "again") app.relaunch();
  app.quit();
}

/**
 * The start, from the port to an answer. `port()` finds the port, `start(port)` starts the
 * server, `wait(port)` is `waitForServer` for it, and `ask(ending)` asks the person
 * (`askUntilChosen`); `quitting()` is true once the app is closing. Returns `{ run }`: `run()`
 * resolves with the port once the server answers, or with null when the app is quitting
 * instead (the person chose *Try again* or *Close*, or quit while it waited).
 */
function theStart({ app, quitting, port, start, wait, ask }) {
  /** Say why the start did not finish, and do as the person chooses. The startup window stays
   *  under the question (`askUntilChosen`); on "wait" the wait goes on in it. */
  async function whatNow(ending) {
    let choice;
    try {
      choice = await ask(ending);
    } catch {
      // A question that cannot be asked must not leave an app open that asks nothing: it closes.
      choice = "close";
    }
    if (choice !== "wait") doAsChosen(app, choice);
    return choice;
  }

  async function run() {
    let at;
    try {
      at = await port();
      start(at);
    } catch (error) {
      // Before any server: no port, or no data folder.
      if (!quitting()) await whatNow({ kind: "other", error });
      return null;
    }
    for (;;) {
      const ending = await wait(at);
      if (ending === null) return at;
      if (quitting() || (await whatNow(ending)) !== "wait") return null;
    }
  }

  return { run };
}

/**
 * The server stopped by itself. While the app starts, the wait says why (`theStart`); while it
 * quits, that was the quit. Once its window is open the person is told, and chooses. Resolves
 * with the choice, or null when nothing was asked.
 */
async function afterItStopped({ code, signal }, { app, quitting, open, ask }) {
  if (quitting() || !open()) return null;
  let choice;
  try {
    choice = await ask({ kind: "stopped", code, signal });
  } catch {
    // An app whose service has gone and which cannot say so is of no use open.
    choice = "close";
  }
  doAsChosen(app, choice);
  return choice;
}

/**
 * The app was opened again: its window comes forward, or while it starts the startup window,
 * which until 2026-11-25 nothing did, and the second click looked as lost as the first (A9).
 * A question either holds comes with it: it is modal to that window (`askUntilChosen`). Until
 * the second pass a failed start's question stood alone over a hidden startup window, and a
 * second click brought nothing forward. Says which came forward: "window", "splash" or
 * "nothing".
 */
function bringForward({ mainWindow, splash }) {
  if (alive(mainWindow)) {
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.focus();
    return "window";
  }
  if (alive(splash)) {
    if (splash.isMinimized()) splash.restore();
    splash.show();
    splash.focus();
    return "splash";
  }
  return "nothing";
}

module.exports = {
  ERRORS_FOR_MS,
  STARTUP_TIMEOUT_MS,
  afterItStopped,
  askHealth,
  askUntilChosen,
  bringForward,
  doAsChosen,
  startServer,
  theStart,
  waitForServer,
};
