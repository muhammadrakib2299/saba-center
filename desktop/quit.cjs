/*
 * Closing the app (D238), as the window wires it: what `before-quit`, Windows ending the session
 * and a second start while it closes each do.
 *
 * Everything that closes the app comes to `before-quit`: Exit, the last window closing, a start
 * that failed, and Windows ending the session. The windows go at once, since the person asked to
 * exit; the quit itself waits for the server, which can take a few seconds while a task
 * finishes, and is then asked for again, which goes through.
 *
 * The mark first: the next start reads it and gives whatever was running its attempt back
 * (`worker.STOP_ASKED_FILE`, review W2), as closing the app during an import is not the import
 * failing. Only while the server is still running: one that died by itself is a crash, and must
 * count. Then the server is asked to stop, and ended outright only if it has not (`stop.cjs`).
 *
 * Windows ending the session with the app open (a shutdown, a restart or a sign-out): Electron
 * does not emit `before-quit` for that, so the mark was never written and a job running when
 * Windows Update restarted the PC counted as a crash. Every window hears it, and quitting runs
 * `before-quit` at once, which writes the mark before anything waits: once the session ends,
 * Windows may end this process at any moment. Not on `query-session-end`, when Windows only asks:
 * the session may still go on, and a mark left by a stop that never came would forgive the next
 * real crash.
 *
 * Until 2026-11-25 this was in `main.cjs`, where only its text could be read by a test (install
 * review, second pass). No Electron in here, so `node --test` can hold it (`quit.test.cjs`):
 * `app` and `BrowserWindow` are handed in.
 */
const { isRunning } = require("./stop.cjs");

/**
 * Wire the app's quit. `server()` is the server's process, or null before there is one;
 * `markTheStop()` writes the mark and never throws; `stopTheServer(child)` resolves once it has
 * stopped or been ended. Returns what the rest of the window asks of it:
 *
 * - `quitting`: true from the first quit on. A window's own close asks nothing then, and a
 *   server that stops is not said to have stopped.
 * - `quit()`: the person chose to exit.
 * - `openedAgain(bringForward)`: the app was started again. While it closes it opens again
 *   once it has gone, once however many times it was clicked; otherwise `bringForward()`.
 */
function closeTheApp({ app, BrowserWindow, server, markTheStop, stopTheServer }) {
  let quitting = false;
  let stopping = false;
  let serverStopped = false;
  let reopening = false;

  app.on("before-quit", (event) => {
    quitting = true;
    const child = server();
    if (serverStopped || !child || !isRunning(child)) return;
    event.preventDefault();
    if (stopping) return;
    stopping = true;
    markTheStop();
    for (const window of BrowserWindow.getAllWindows()) window.hide();
    // Asked at once, as the session's end may not leave time for more. Whatever becomes of the
    // stop, the app quits once it is over: a stop that failed must not leave a hidden app that
    // never closes.
    let stopped;
    try {
      stopped = Promise.resolve(stopTheServer(child));
    } catch (error) {
      stopped = Promise.reject(error);
    }
    stopped
      .catch(() => {})
      .then(() => {
        serverStopped = true;
        app.quit();
      });
  });

  app.on("browser-window-created", (_event, window) => {
    window.on("session-end", () => {
      quitting = true;
      app.quit();
    });
  });

  app.on("window-all-closed", () => {
    app.quit();
  });

  return {
    get quitting() {
      return quitting;
    },
    quit() {
      quitting = true;
      app.quit();
    },
    openedAgain(bringForward) {
      if (!quitting) {
        bringForward();
        return;
      }
      // Opened again while this one is still closing, its server finishing a task: it opens
      // again once this one has gone, rather than the click being lost.
      if (!reopening) {
        reopening = true;
        app.relaunch();
      }
    },
  };
}

/**
 * The page's mark while a recovery key it shows is the only copy of it (D244: `recoveryKey.ts`'s
 * `UNSAVED_KEY_FLAG`, set by `holdTheKeyOnScreen` on the first run's screen and in a new key's
 * dialog). Read before Exit is asked, since the window has no `beforeunload` that a person could
 * answer: one there cancels Exit without a word.
 */
const KEY_ON_SCREEN = "document.body.dataset.unsavedKey === '1'";

/**
 * Whether the page in `webContents` shows a recovery key nobody has said is saved. A page that
 * cannot be asked in time (crashed, hung, not there) counts as showing none: the ordinary
 * question is asked then, never none at all, and the window can always be closed.
 */
async function keyOnScreen(webContents, withinMs = 1500) {
  let timer;
  try {
    const late = new Promise((resolve) => {
      timer = setTimeout(() => resolve(false), withinMs);
    });
    const said = Promise.resolve(webContents.executeJavaScript(KEY_ON_SCREEN)).then(
      (answer) => answer === true,
    );
    return await Promise.race([said, late]);
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
  }
}

/**
 * What closing the window asks (D238, D244). Cancel is the default either way. With a recovery
 * key on screen the question says what Exit costs: the key is not shown again, and the next
 * sign-in asks for a new one (*Recovery key not saved*), with the password.
 */
function exitQuestion(keyShown) {
  const asked = {
    buttons: ["Exit", "Cancel"],
    defaultId: 1,
    cancelId: 1,
    title: "Exit Saba Center?",
    // Two plain buttons, side by side. Without it Electron on Windows draws any button not named
    // like a standard one as a *command link* -- "Exit" became a blue arrow and a line of text
    // floating in the middle of the box, Cancel alone looking like a button (2026-12-09, the
    // owner's screenshot of closing the app).
    noLink: true,
  };
  if (!keyShown) {
    return {
      ...asked,
      type: "question",
      message: "Exit Saba Center?",
      detail: "Background work stops until you open it again.",
    };
  }
  return {
    ...asked,
    type: "warning",
    message: "Your recovery key has not been saved.",
    detail:
      "The key on screen is not shown again. Copy, download or print it first, then tick that " +
      "it is saved. If you exit now, the next sign-in asks you to make a new one, with your " +
      "password. Background work stops until you open Saba Center again.",
  };
}

module.exports = { closeTheApp, exitQuestion, keyOnScreen };
