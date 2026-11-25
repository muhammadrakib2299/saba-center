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

module.exports = { closeTheApp };
