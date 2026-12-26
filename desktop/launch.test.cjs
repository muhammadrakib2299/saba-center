/*
 * The app's start: its server started, waited for, and asked about when it does not answer
 * (`launch.cjs`).
 *
 *   node --test desktop/
 *
 * Run by `scripts/build_installer.py` before anything is wrapped. The servers are real
 * processes where how Node reports them is the point (a program that is not there, one that
 * stops); the dialog, the app and the windows are stand-ins.
 */
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { EventEmitter } = require("node:events");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const {
  ERRORS_FOR_MS,
  STARTUP_TIMEOUT_MS,
  afterItStopped,
  askHealth,
  askUntilChosen,
  bringForward,
  startServer,
  theStart,
  waitForServer,
} = require("./launch.cjs");
const { closeTheApp } = require("./quit.cjs");
const { isRunning } = require("./stop.cjs");
const { LABELS, whyItDidNotStart } = require("./startup.cjs");

const HOST = "127.0.0.1";
const LOGS = path.join(os.tmpdir(), "saba-center-launch-logs");

/** Electron's app, as far as a start goes: `app.quit()` emits `before-quit` at once. */
class AnApp extends EventEmitter {
  constructor() {
    super();
    this.done = [];
  }

  quit() {
    this.done.push("quit");
    let prevented = false;
    this.emit("before-quit", { preventDefault: () => (prevented = true) });
    if (!prevented) this.done.push("gone");
  }

  relaunch() {
    this.done.push("relaunch");
  }
}

/** A window, as far as being brought forward, hidden or shown again goes. */
class AWindow {
  constructor({ minimized = false } = {}) {
    this.minimized = minimized;
    this.destroyed = false;
    this.did = [];
  }

  isDestroyed() {
    return this.destroyed;
  }

  isMinimized() {
    return this.minimized;
  }

  restore() {
    this.did.push("restore");
  }

  show() {
    this.did.push("show");
  }

  hide() {
    this.did.push("hide");
  }

  focus() {
    this.did.push("focus");
  }
}

/** Until `ready()` says so, checked every few milliseconds. */
async function until(ready, withinMs = 5_000) {
  const deadline = Date.now() + withinMs;
  while (!ready()) {
    if (Date.now() > deadline) throw new Error("waited too long");
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
}

/** A clock the wait reads, moved on by its own pauses. */
function aClock() {
  let at = 0;
  return { now: () => at, sleep: async (ms) => void (at += ms) };
}

/** A local server that answers its health with `status`, and its address. */
async function aHealth(status) {
  const server = http.createServer((request, response) => {
    response.writeHead(request.url === "/api/v1/health" ? status : 404).end("{}");
  });
  await new Promise((resolve) => server.listen(0, HOST, resolve));
  return { server, port: server.address().port };
}

// ---------------------------------------------------------------------------- the start

test("a server that is not there never ran, is said as missing, and holds up no quit", async () => {
  const missing = path.join(os.tmpdir(), "saba-center-not-there", "tgsell-backend.exe");

  const started = startServer({ spawn, executable: missing, options: { stdio: "ignore" } });
  await until(() => started.ending !== null);

  assert.equal(started.ending.kind, "launch");
  assert.equal(started.ending.error.code, "ENOENT");
  assert.equal(started.child.pid, undefined, "it never ran");
  assert.ok(started.child.exitCode < 0, `exit code ${started.child.exitCode}`);
  assert.equal(isRunning(started.child), false);
  const words = whyItDidNotStart(started.ending, { executable: missing, logs: LOGS });
  assert.equal(words.message, "Part of Saba Center is missing.");

  // The quit that follows waits for nothing and marks nothing: there was no server to stop.
  const app = new AnApp();
  let marks = 0;
  closeTheApp({
    app,
    BrowserWindow: { getAllWindows: () => [] },
    server: () => started.child,
    markTheStop: () => (marks += 1),
    stopTheServer: () => assert.fail("a server that never ran is not stopped"),
  });
  app.quit();
  assert.deepEqual(app.done, ["quit", "gone"]);
  assert.equal(marks, 0);
});

for (const code of ["EPERM", "UNKNOWN"]) {
  test(`a program Windows will not start is thrown (${code}), and said as blocked`, () => {
    const refusing = () => {
      throw Object.assign(new Error(`spawn ${code}`), { code });
    };

    const started = startServer({ spawn: refusing, executable: "tgsell-backend.exe", options: {} });

    assert.equal(started.child, null);
    assert.equal(started.ending.kind, "launch");
    assert.equal(started.ending.error.code, code);
    const words = whyItDidNotStart(started.ending, { executable: "x.exe", logs: LOGS });
    assert.equal(words.message, "Part of Saba Center was blocked.");
  });
}

test("a server that stops before it answers ends the wait with its code, told once", async () => {
  const quits = (_executable, _args, options) =>
    spawn(process.execPath, ["-e", "process.exit(3)"], options);
  const told = [];

  const started = startServer({
    spawn: quits,
    executable: "tgsell-backend",
    options: { stdio: "ignore" },
    onExit: (code, signal) => told.push([code, signal]),
  });
  const ending = await waitForServer({ ending: () => started.ending, health: async () => null });

  assert.deepEqual(ending, { kind: "exit", code: 3, signal: null });
  assert.deepEqual(told, [[3, null]]);
});

test("an error from a server that runs is not its end", () => {
  const child = Object.assign(new EventEmitter(), { pid: 4242 });

  const started = startServer({ spawn: () => child, executable: "tgsell-backend", options: {} });
  child.emit("error", Object.assign(new Error("kill EPERM"), { code: "EPERM" }));

  assert.equal(started.ending, null, "it still runs, and the wait goes on");
  child.emit("exit", 0, null);
  assert.deepEqual(started.ending, { kind: "exit", code: 0, signal: null });
});

// ----------------------------------------------------------------------------- the wait

test("health is what /api/v1/health answers, and an answer is told apart from none", async () => {
  const healthy = await aHealth(200);
  const failing = await aHealth(503);
  const nobody = await aHealth(200);
  await new Promise((resolve) => nobody.server.close(resolve));
  try {
    assert.equal(await askHealth(HOST, healthy.port), 200);
    assert.equal(await askHealth(HOST, failing.port), 503);
    assert.equal(await askHealth(HOST, nobody.port), null, "nothing listening");
  } finally {
    await new Promise((resolve) => healthy.server.close(resolve));
    await new Promise((resolve) => failing.server.close(resolve));
  }
});

test("a server that answers ends the wait", async () => {
  const { server, port } = await aHealth(200);
  try {
    const ending = await waitForServer({ ending: () => null, health: () => askHealth(HOST, port) });
    assert.equal(ending, null);
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }
});

test("no answer in two minutes is a timeout, and the startup window is told as it waits", async () => {
  const clock = aClock();
  let told = 0;

  const ending = await waitForServer({
    ending: () => null,
    health: async () => null,
    onWait: () => (told += 1),
    ...clock,
  });

  assert.deepEqual(ending, { kind: "timeout" });
  assert.equal(clock.now(), STARTUP_TIMEOUT_MS);
  assert.equal(STARTUP_TIMEOUT_MS, 120_000);
  assert.ok(told > 100, `told ${told} times`);
});

test("a server that answers with an error for fifteen seconds ends the wait, with its status", async () => {
  const clock = aClock();

  const ending = await waitForServer({ ending: () => null, health: async () => 500, ...clock });

  assert.deepEqual(ending, { kind: "unhealthy", status: 500 });
  assert.equal(ERRORS_FOR_MS, 15_000);
  assert.ok(clock.now() >= ERRORS_FOR_MS && clock.now() < ERRORS_FOR_MS + 1_000, `${clock.now()}`);
});

test("an error now and then is waited through, and a 200 after it opens the app", async () => {
  const clock = aClock();
  // Ten seconds of errors, a moment with no answer, ten more, then healthy.
  const health = async () => {
    const at = clock.now();
    if (at < 10_000) return 500;
    if (at < 10_400) return null;
    if (at < 20_400) return 503;
    return 200;
  };

  assert.equal(await waitForServer({ ending: () => null, health, ...clock }), null);
  assert.ok(clock.now() >= 20_400);
});

test("errors that began only just before the two minutes are said as that, and can be waited out", async () => {
  const clock = aClock();
  const health = async () => (clock.now() < STARTUP_TIMEOUT_MS - 5_000 ? null : 502);

  const ending = await waitForServer({ ending: () => null, health, ...clock });

  assert.deepEqual(ending, { kind: "unhealthy", status: 502, lately: true });
  assert.equal(clock.now(), STARTUP_TIMEOUT_MS);
});

// ------------------------------------------------------------------------------- the ask

/** A dialog that answers with the button for each of `choices` in turn. */
function aDialog(choices) {
  const asked = [];
  return {
    asked,
    showMessageBox: async (...args) => {
      const options = args.length === 2 ? args[1] : args[0];
      asked.push({ over: args.length === 2 ? args[0] : null, options });
      const choice = choices[asked.length - 1];
      return { response: options.buttons.indexOf(choice) };
    },
  };
}

test("Open log folder opens it and asks again; the window is the dialog's parent", async () => {
  const words = whyItDidNotStart({ kind: "exit", code: 1, signal: null }, { executable: "x", logs: LOGS });
  const dialog = aDialog(["Open log folder", "Try again"]);
  const opened = [];
  const window = new AWindow();

  const choice = await askUntilChosen(words, {
    dialog,
    shell: { openPath: async (folder) => opened.push(folder) },
    logs: LOGS,
    parent: () => window,
  });

  assert.equal(choice, "again");
  assert.deepEqual(opened, [LOGS]);
  assert.equal(dialog.asked.length, 2);
  assert.equal(dialog.asked[0].over, window);
  const { options } = dialog.asked[0];
  assert.equal(options.buttons[options.defaultId], "Try again");
  assert.equal(options.buttons[options.cancelId], "Close");
});

test("with no window open, the dialog stands alone; after a timeout Keep waiting is first", async () => {
  const words = whyItDidNotStart({ kind: "timeout" }, { executable: "x", logs: LOGS });
  const dialog = aDialog(["Keep waiting"]);
  const gone = new AWindow();
  gone.destroyed = true;

  const choice = await askUntilChosen(words, {
    dialog,
    shell: { openPath: async () => assert.fail("not opened") },
    logs: LOGS,
    parent: () => gone,
  });

  assert.equal(choice, "wait");
  assert.equal(dialog.asked[0].over, null);
  const { options } = dialog.asked[0];
  assert.equal(options.buttons[options.defaultId], "Keep waiting");
  // A server that may be updating its data is not stopped by Esc or by closing the box.
  assert.equal(options.buttons[options.cancelId], "Keep waiting");
});

test("after a timeout, Esc keeps waiting: the answer Windows gives for it is wait", async () => {
  const words = whyItDidNotStart({ kind: "timeout" }, { executable: "x", logs: LOGS });
  const asked = [];
  // Esc, or the box's own close, answers with the cancel button.
  const dialog = {
    showMessageBox: async (options) => {
      asked.push(options);
      return { response: options.cancelId };
    },
  };

  const choice = await askUntilChosen(words, {
    dialog,
    shell: { openPath: async () => assert.fail("not opened") },
    logs: LOGS,
  });

  assert.equal(choice, "wait");
  assert.equal(asked.length, 1);
});

// ------------------------------------------------------------------------- the whole start

/**
 * A start wired with stand-ins, asked as `main.cjs` asks, over the startup window: `waits` are
 * what each wait ends with, `answers` what the person chooses each time they are asked, and
 * `whileAsked()` what else happens while they are. What happened is in `seen`: the kinds asked
 * about, and the window each question was over.
 */
function aStart({
  waits = [null],
  answers = [],
  port = async () => 18765,
  quitting = false,
  whileAsked = () => {},
} = {}) {
  const app = new AnApp();
  const splash = new AWindow();
  const seen = { started: [], asked: [], over: [] };
  const state = { quitting };
  const dialog = {
    showMessageBox: async (...args) => {
      const options = args[args.length - 1];
      seen.over.push(args.length === 2 ? args[0] : null);
      whileAsked(splash);
      return { response: options.buttons.indexOf(LABELS[answers.shift()]) };
    },
  };
  const starting = theStart({
    app,
    quitting: () => state.quitting,
    port,
    start: (at) => seen.started.push(at),
    wait: async () => waits.shift(),
    ask: (ending) => {
      seen.asked.push(ending.kind);
      const words = whyItDidNotStart(ending, { executable: "x", logs: LOGS });
      return askUntilChosen(words, {
        dialog,
        shell: { openPath: async () => {} },
        logs: LOGS,
        parent: () => splash,
      });
    },
  });
  return { app, splash, seen, starting, state };
}

test("a server that answers opens the app at its port, and nothing is asked", async () => {
  const { app, seen, starting } = aStart();

  assert.equal(await starting.run(), 18765);
  assert.deepEqual(seen.started, [18765]);
  assert.deepEqual(seen.asked, []);
  assert.deepEqual(app.done, []);
});

test("a timeout, then Keep waiting, then an answer: asked over the startup window, the app opens", async () => {
  const { app, splash, seen, starting } = aStart({
    waits: [{ kind: "timeout" }, null],
    answers: ["wait"],
  });

  assert.equal(await starting.run(), 18765);
  assert.deepEqual(seen.asked, ["timeout"]);
  assert.deepEqual(seen.over, [splash], "the question is the startup window's");
  assert.deepEqual(splash.did, [], "which stays under it, and the wait goes on in it");
  assert.deepEqual(app.done, [], "not started again, not quit");
});

test("Try again starts the app afresh once it has quit; the startup window stays until then", async () => {
  const { app, splash, starting } = aStart({
    waits: [{ kind: "exit", code: 1, signal: null }],
    answers: ["again"],
  });

  assert.equal(await starting.run(), null);
  assert.deepEqual(app.done, ["relaunch", "quit", "gone"]);
  assert.deepEqual(splash.did, []);
});

test("Close quits, and starts nothing again", async () => {
  const { app, starting } = aStart({
    waits: [{ kind: "launch", error: { code: "ENOENT" } }],
    answers: ["close"],
  });

  assert.equal(await starting.run(), null);
  assert.deepEqual(app.done, ["quit", "gone"]);
});

test("a start that fails before any server is asked about too", async () => {
  const { seen, starting } = aStart({
    port: async () => {
      throw new Error("no data folder");
    },
    answers: ["close"],
  });

  assert.equal(await starting.run(), null);
  assert.deepEqual(seen.asked, ["other"]);
  assert.deepEqual(seen.started, []);
});

test("an app that is quitting while it waits asks nothing", async () => {
  const { app, seen, starting } = aStart({
    waits: [{ kind: "exit", code: 1, signal: null }],
    quitting: true,
  });

  assert.equal(await starting.run(), null);
  assert.deepEqual(seen.asked, []);
  assert.deepEqual(app.done, []);
});

test("a question that cannot be asked closes the app rather than leave it open asking nothing", async () => {
  const app = new AnApp();
  const starting = theStart({
    app,
    quitting: () => false,
    port: async () => 18765,
    start: () => {},
    wait: async () => ({ kind: "timeout" }),
    ask: async () => {
      throw new Error("no dialog");
    },
  });

  assert.equal(await starting.run(), null);
  assert.deepEqual(app.done, ["quit", "gone"]);
});

// ------------------------------------------------------------------------ opened again

test("opened again while it starts, the startup window comes forward", () => {
  const splash = new AWindow({ minimized: true });

  assert.equal(bringForward({ mainWindow: null, splash }), "splash");
  assert.deepEqual(splash.did, ["restore", "show", "focus"]);
});

test("opened again while a failed start is asked about, the startup window comes forward with it", async () => {
  // Until the second pass it was hidden for the question, which stood alone, and nothing came.
  const forward = [];
  const { seen, splash, starting } = aStart({
    waits: [{ kind: "exit", code: 1, signal: null }],
    answers: ["close"],
    whileAsked: (window) => forward.push(bringForward({ mainWindow: null, splash: window })),
  });

  await starting.run();

  assert.deepEqual(forward, ["splash"]);
  assert.deepEqual(splash.did, ["show", "focus"]);
  assert.deepEqual(seen.over, [splash], "the question is modal to it, so it comes too");
});

test("opened again once it is open, its window comes forward, not the startup window", () => {
  const window = new AWindow();
  const splash = new AWindow();

  assert.equal(bringForward({ mainWindow: window, splash }), "window");
  assert.deepEqual(window.did, ["focus"]);
  assert.deepEqual(splash.did, []);
});

test("with no window at all, nothing comes forward", () => {
  const closed = new AWindow();
  closed.destroyed = true;

  assert.equal(bringForward({ mainWindow: null, splash: closed }), "nothing");
  assert.equal(bringForward({ mainWindow: null, splash: null }), "nothing");
});

// --------------------------------------------------------------------- a stop, later on

test("a server that stops once the app is open is said, and the choice is done", async () => {
  const app = new AnApp();
  const asked = [];

  const choice = await afterItStopped(
    { code: 3221225477, signal: null },
    {
      app,
      quitting: () => false,
      open: () => true,
      ask: async (ending) => {
        asked.push(ending);
        return "again";
      },
    },
  );

  assert.equal(choice, "again");
  assert.deepEqual(asked, [{ kind: "stopped", code: 3221225477, signal: null }]);
  assert.deepEqual(app.done, ["relaunch", "quit", "gone"]);
});

test("a server that stops while the app starts or quits asks nothing here", async () => {
  for (const [quitting, open] of [
    [true, true],
    [false, false],
  ]) {
    const app = new AnApp();
    const choice = await afterItStopped(
      { code: 1, signal: null },
      {
        app,
        quitting: () => quitting,
        open: () => open,
        ask: async () => assert.fail("asked"),
      },
    );
    assert.equal(choice, null);
    assert.deepEqual(app.done, []);
  }
});

test("the logs folder a dialog opens is made first", async () => {
  const logs = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "saba-center-launch-")), "logs");
  const words = whyItDidNotStart({ kind: "exit", code: 1, signal: null }, { executable: "x", logs });

  await askUntilChosen(words, {
    dialog: aDialog(["Open log folder", "Close"]),
    shell: { openPath: async () => {} },
    logs,
  });

  assert.ok(fs.statSync(logs).isDirectory());
});
