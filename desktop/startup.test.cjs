/*
 * A start that does not finish says why, and what can be done (`startup.cjs`).
 *
 *   node --test desktop/
 *
 * Run by `scripts/build_installer.py` before anything is wrapped.
 */
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const {
  CONSOLE_LOG,
  DESKTOP_LOG,
  DESKTOP_LOG_BYTES,
  LABELS,
  lastLines,
  openConsoleLog,
  splashLine,
  splashPage,
  whyItDidNotStart,
  writeDown,
} = require("./startup.cjs");

const EXE = "C:\\Users\\a\\AppData\\Local\\Programs\\Saba Center\\resources\\backend\\tgsell-backend.exe";
const LOGS = "C:\\Users\\a\\AppData\\Local\\Saba Center\\data\\logs";

function aFolder() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "saba-center-startup-"));
}

function ended(child) {
  return new Promise((resolve) => child.once("exit", (code) => resolve(code)));
}

// ----------------------------------------------------------------------- the console's file

test("the server's console is written into the log folder, which is made", async () => {
  const logs = path.join(aFolder(), "data", "logs");

  const { fd, file, error } = openConsoleLog(logs);
  assert.notEqual(fd, null);
  assert.equal(error, null);
  assert.equal(file, path.join(logs, CONSOLE_LOG));
  // A server as the window starts one: its out and its err are the file.
  const child = spawn(
    process.execPath,
    ["-e", "console.log('Started server process'); console.error('Traceback: it broke'); process.exit(3)"],
    { stdio: ["ignore", fd, fd] },
  );
  fs.closeSync(fd);

  assert.equal(await ended(child), 3);
  assert.deepEqual(lastLines(file), [
    "Started server process",
    "Traceback: it broke",
  ]);
});

test("the start before is kept as .1, and this start's file begins empty", () => {
  const logs = aFolder();
  fs.writeFileSync(path.join(logs, CONSOLE_LOG), "the start before\n");
  fs.writeFileSync(path.join(logs, `${CONSOLE_LOG}.1`), "the start before that\n");

  fs.closeSync(openConsoleLog(logs).fd);

  assert.equal(fs.readFileSync(path.join(logs, `${CONSOLE_LOG}.1`), "utf8"), "the start before\n");
  assert.equal(fs.readFileSync(path.join(logs, CONSOLE_LOG), "utf8"), "");
});

test("a folder that cannot be made is no file, and why, and nothing thrown", () => {
  const file = path.join(aFolder(), "a file");
  fs.writeFileSync(file, "");

  const opened = openConsoleLog(path.join(file, "logs"));

  assert.equal(opened.fd, null);
  assert.equal(opened.file, path.join(file, "logs", CONSOLE_LOG));
  assert.ok(opened.error && opened.error.code, `${opened.error}`);
});

test("the last lines are the ones that say something, each short enough to show", () => {
  const file = path.join(aFolder(), CONSOLE_LOG);
  const many = Array.from({ length: 40 }, (_, i) => `line ${i}`);
  fs.writeFileSync(file, `${many.join("\r\n")}\r\n\r\n   \r\n${"x".repeat(1000)}\r\n`);

  const lines = lastLines(file);

  assert.equal(lines.length, 15);
  assert.equal(lines[0], "line 26");
  assert.equal(lines[13], "line 39");
  assert.ok(lines[14].length <= 240 && lines[14].endsWith("…"));
});

test("only the end of a long file is read, from a whole line", () => {
  const file = path.join(aFolder(), CONSOLE_LOG);
  fs.writeFileSync(file, `${"y".repeat(100 * 1024)}\nthe last line\n`);

  assert.deepEqual(lastLines(file), ["the last line"]);
});

test("no file is no lines", () => {
  assert.deepEqual(lastLines(path.join(aFolder(), "not there.log")), []);
});

// ---------------------------------------------------------------------------- the words

function said(ending, lines = []) {
  return whyItDidNotStart(ending, { executable: EXE, logs: LOGS, lines });
}

test("a server that is not there is a part missing, named, and an antivirus is the likely why", () => {
  const error = Object.assign(new Error(`spawn ${EXE} ENOENT`), { code: "ENOENT" });

  const words = said({ kind: "launch", error });

  assert.equal(words.title, "Saba Center could not start");
  assert.equal(words.message, "Part of Saba Center is missing.");
  assert.ok(words.detail.includes(EXE));
  assert.match(words.detail, /antivirus/);
  assert.match(words.detail, /install Saba Center again/);
});

test("a server Windows would not start is a part blocked, with Windows' own word for it", () => {
  for (const code of ["EPERM", "EACCES", "UNKNOWN"]) {
    const words = said({ kind: "launch", error: Object.assign(new Error(`spawn ${code}`), { code }) });

    assert.equal(words.message, "Part of Saba Center was blocked.", code);
    assert.ok(words.detail.includes(`(${code})`), code);
    assert.ok(words.detail.includes(EXE), code);
    assert.match(words.detail, /antivirus/, code);
  }
});

test("a server that stopped while starting says its code and shows its last lines", () => {
  const lines = ["Traceback (most recent call last):", "RuntimeError: the database is locked"];

  const words = said({ kind: "exit", code: 1, signal: null }, lines);

  assert.equal(words.title, "Saba Center could not start", "not 'stopped': it never started");
  assert.equal(words.type, "error");
  assert.match(words.detail, /ended with code 1\./);
  assert.ok(words.detail.includes(lines.join("\n")));
  assert.ok(words.detail.endsWith(`Its logs are in:\n${LOGS}`));
});

test("one that wrote nothing says so", () => {
  const words = said({ kind: "exit", code: 1, signal: null });

  assert.match(words.detail, /code 1 and wrote nothing/);
  assert.match(words.detail, /antivirus/);
});

test("a console that could not be kept is said so, not taken for a server that wrote nothing", () => {
  const notKept = {
    fd: null,
    file: `${LOGS}\\backend-console.log`,
    error: Object.assign(new Error("EACCES: permission denied"), { code: "EACCES" }),
  };

  for (const ending of [
    { kind: "exit", code: 1, signal: null },
    { kind: "timeout" },
    { kind: "stopped", code: 1, signal: null },
  ]) {
    const words = whyItDidNotStart(ending, { executable: EXE, logs: LOGS, notKept });

    assert.ok(
      words.detail.includes(
        `What it wrote could not be kept, so none of it is shown here: ${notKept.file} ` +
          "could not be written (EACCES).",
      ),
      ending.kind,
    );
    assert.doesNotMatch(words.detail, /wrote nothing/, ending.kind);
  }
  const exit = whyItDidNotStart({ kind: "exit", code: 1, signal: null }, { executable: EXE, logs: LOGS, notKept });
  assert.ok(exit.detail.startsWith("It ended with code 1.\n\n"));
  assert.doesNotMatch(exit.detail, /antivirus/, "no guess beside a file that could not be made");
});

// The server refuses some starts in words of its own, and stops (D241): data a newer Saba Center
// wrote, a copy before an update that could not be made. Its command line says a refusal as one
// line, `error [code]: message` (`cli.main`).
const NEWER =
  "error [schema.newer]: This PC's data was written by a newer Saba Center. Install the newest " +
  "Saba Center from the App Store at sabamobela.com; nothing was changed.";

test("a server that said why it would not start is shown in its own words, and no guess", () => {
  const words = said({ kind: "exit", code: 2, signal: null }, [NEWER]);

  assert.equal(words.title, "Saba Center could not start");
  assert.equal(words.message, "This PC's data was written by a newer Saba Center.");
  assert.ok(
    words.detail.startsWith(
      "Install the newest Saba Center from the App Store at sabamobela.com; nothing was changed.\n\n",
    ),
  );
  assert.match(words.detail, /ended with code 2\./);
  assert.doesNotMatch(words.detail, /antivirus/, "the server said why: no guess stands beside it");
  assert.ok(words.detail.endsWith(`Its logs are in:\n${LOGS}`));
  assert.deepEqual(words.choices, ["folder", "again", "close"]);
});

test("a refusal of one sentence is the message, and the detail says how it ended", () => {
  const words = said({ kind: "exit", code: 2, signal: null }, ["error [schema.error]: No."]);

  assert.equal(words.message, "No.");
  assert.ok(words.detail.startsWith("It ended with code 2."));
});

test("only a line the command line refuses with is taken for the server's words, the last one", () => {
  const traceback = [
    "Traceback (most recent call last):",
    '  File "app/server/cli.py", line 1161, in main',
    "RuntimeError: error [x]: inside a traceback, not a refusal",
  ];
  const guessed = said({ kind: "exit", code: 1, signal: null }, traceback);
  assert.equal(guessed.message, "Saba Center's local service stopped while it was starting.");

  const words = said({ kind: "exit", code: 2, signal: null }, ["error [a.b]: First.", NEWER]);
  assert.equal(words.message, "This PC's data was written by a newer Saba Center.");
});

test("a server left running without its window is said in the server's words, and what ends it", () => {
  // `cli._single_instance`, in the installed app: the lock is held by the app's own server, left
  // behind when Saba Center was ended in Task Manager (second pass).
  const left =
    "error [serve.already_running]: Saba Center's local service is already running (pid 4242) " +
    "on this PC, without its window. End tgsell-backend.exe in Task Manager, on its Details " +
    "tab, or restart Windows; then open Saba Center again.";

  const words = said({ kind: "exit", code: 2, signal: null }, ["INFO: something before", left]);

  assert.equal(
    words.message,
    "Saba Center's local service is already running (pid 4242) on this PC, without its window.",
  );
  assert.ok(
    words.detail.startsWith(
      "End tgsell-backend.exe in Task Manager, on its Details tab, or restart Windows; then " +
        "open Saba Center again.\n\nIt ended with code 2.",
    ),
  );
  assert.doesNotMatch(words.detail, /antivirus|other window/);
});

test("a Windows crash's status is said in hex too, as it is looked up", () => {
  const words = said({ kind: "exit", code: 3221225477, signal: null }, ["Windows fatal exception"]);

  assert.match(words.detail, /code 3221225477 \(0xC0000005\)\./);
});

test("every start that failed offers the log folder, another try and closing", () => {
  const error = Object.assign(new Error("spawn UNKNOWN"), { code: "UNKNOWN" });
  for (const ending of [
    { kind: "launch", error },
    { kind: "exit", code: 1, signal: null },
    { kind: "other", error: new Error("no port") },
  ]) {
    const words = said(ending);

    assert.deepEqual(words.choices, ["folder", "again", "close"], ending.kind);
    assert.deepEqual(words.buttons, ["Open log folder", "Try again", "Close"], ending.kind);
    assert.ok(words.detail.includes(LOGS), ending.kind);
  }
});

test("a server that has not answered yet may still be working: waiting is offered first", () => {
  const words = said({ kind: "timeout" }, ["Running upgrade 0086 -> 0087"]);

  assert.equal(words.title, "Saba Center could not start");
  assert.equal(words.type, "warning", "it may yet answer");
  assert.deepEqual(words.choices, ["wait", "folder", "again", "close"]);
  assert.equal(words.buttons[0], LABELS.wait);
  assert.match(words.detail, /antivirus/);
  assert.match(
    words.detail,
    /Try again and Close stop it where it is, which may be part-way through updating its data\./,
  );
  assert.ok(words.detail.includes("Running upgrade 0086 -> 0087"));
});

test("a server that answers with an error is said as that, with the status, and its log named", () => {
  const words = said({ kind: "unhealthy", status: 500 }, ["INFO:     Application startup complete."]);

  assert.equal(words.title, "Saba Center could not start");
  assert.equal(words.type, "error");
  assert.equal(words.message, "Saba Center's local service started, but answers with an error.");
  assert.ok(
    words.detail.startsWith(
      "It is running, and asked whether it is ready it answered with error 500 each time. Why " +
        "is written in its own log, app.jsonl, in the folder below.",
    ),
  );
  assert.doesNotMatch(words.detail, /antivirus|two minutes/);
  assert.ok(words.detail.includes("Application startup complete."));
  assert.ok(words.detail.endsWith(`Its logs are in:\n${LOGS}`));
  assert.deepEqual(words.choices, ["folder", "again", "close"]);

  // Errors for a moment, at the end of the two minutes: not "each time", and it may yet come.
  const lately = said({ kind: "unhealthy", status: 502, lately: true }, []);
  assert.doesNotMatch(lately.detail, /each time/);
  assert.match(lately.detail, /its last answer was error 502/);
  assert.match(lately.detail, /You can keep waiting/);
  assert.equal(lately.type, "warning");
  assert.deepEqual(lately.choices, ["wait", "folder", "again", "close"]);
});

test("a page that could not be loaded is written down before it is said", () => {
  const main = fs.readFileSync(path.join(__dirname, "main.cjs"), "utf8");
  const failed = main.slice(main.indexOf("mainWindow.loadURL(url).catch"));
  const box = failed.slice(0, failed.indexOf("app.quit()"));
  assert.match(box, /writeDown\([^;]*kind: "other", error[^;]*;\s+dialog\.showErrorBox/s);
});

test("a server that stopped while the app was open is 'stopped', and can be started again", () => {
  const words = said({ kind: "stopped", code: 1, signal: null }, ["MemoryError"]);

  assert.equal(words.title, "Saba Center stopped");
  assert.deepEqual(words.buttons, ["Open log folder", "Start again", "Close"]);
  assert.ok(words.detail.includes("MemoryError"));
});

test("anything else before the start says what it was", () => {
  const words = said({ kind: "other", error: new Error("EPERM: operation not permitted, mkdir") });

  assert.ok(words.detail.startsWith("EPERM: operation not permitted, mkdir"));
});

// ------------------------------------------------- what was said, on disk (install review, second pass)

const AT = () => new Date("2026-11-25T16:58:08.123Z");

test("an ending is written down: when, its kind, Windows' code and the program, and the words", () => {
  const logs = path.join(aFolder(), "data", "logs");
  const error = Object.assign(new Error(`spawn ${EXE} ENOENT`), { code: "ENOENT", path: EXE });
  const ending = { kind: "launch", error };
  const words = said(ending);

  const file = writeDown(logs, ending, words, { executable: EXE, now: AT });

  assert.equal(file, path.join(logs, DESKTOP_LOG));
  const indented = words.detail
    .split("\n")
    .map((line) => (line === "" ? "" : `  ${line}`))
    .join("\n");
  assert.equal(
    fs.readFileSync(file, "utf8"),
    `2026-11-25T16:58:08.123Z launch ENOENT ${EXE}\n` +
      `  Saba Center could not start\n  Part of Saba Center is missing.\n${indented}\n\n`,
  );
});

test("a program Windows would not start is written down with the program, though spawn threw", () => {
  const logs = aFolder();
  const ending = { kind: "launch", error: Object.assign(new Error("spawn EPERM"), { code: "EPERM" }) };

  writeDown(logs, ending, said(ending), { executable: EXE, now: AT });

  assert.ok(fs.readFileSync(path.join(logs, DESKTOP_LOG), "utf8").startsWith(`2026-11-25T16:58:08.123Z launch EPERM ${EXE}\n`));
});

test("every way a start ends is added, one after another", () => {
  const logs = aFolder();
  const endings = [
    { kind: "exit", code: 2, signal: null },
    { kind: "timeout" },
    { kind: "stopped", code: null, signal: "SIGTERM" },
    { kind: "unhealthy", status: 500 },
    { kind: "other", error: new Error("no port") },
  ];

  for (const ending of endings) writeDown(logs, ending, said(ending), { now: AT });

  const written = fs.readFileSync(path.join(logs, DESKTOP_LOG), "utf8");
  // Each entry begins at its time; what was said is indented under it.
  const heads = written.split("\n").filter((line) => /^\d{4}-/.test(line));
  assert.deepEqual(heads.slice(0, 4), [
    "2026-11-25T16:58:08.123Z exit code 2",
    "2026-11-25T16:58:08.123Z timeout",
    "2026-11-25T16:58:08.123Z stopped code unknown signal SIGTERM",
    "2026-11-25T16:58:08.123Z unhealthy status 500",
  ]);
  assert.ok(heads[4].startsWith("2026-11-25T16:58:08.123Z other Error: no port"), heads[4]);
  assert.equal(heads.length, 5);
  assert.ok(written.includes("\n  Saba Center's local service has not answered for two minutes.\n"));
  assert.ok(written.includes("\n  Something stopped Saba Center before its local service started.\n"));
});

test("a desktop.log grown past its bound is moved aside as .1, and a new one begun", () => {
  const logs = aFolder();
  const file = path.join(logs, DESKTOP_LOG);
  fs.writeFileSync(file, "x".repeat(DESKTOP_LOG_BYTES));
  const ending = { kind: "timeout" };

  writeDown(logs, ending, said(ending), { now: AT });

  assert.equal(fs.statSync(`${file}.1`).size, DESKTOP_LOG_BYTES);
  assert.ok(fs.readFileSync(file, "utf8").startsWith("2026-11-25T16:58:08.123Z timeout\n"));
  assert.ok(fs.statSync(file).size < 4096);
});

test("a log folder that cannot be made writes nothing, and throws nothing", () => {
  const file = path.join(aFolder(), "a file");
  fs.writeFileSync(file, "");
  const ending = { kind: "timeout" };

  assert.equal(writeDown(path.join(file, "logs"), ending, said(ending)), null);
});

// ------------------------------------------------------- the startup window (install review, A9)

function pageOf(url) {
  assert.ok(url.startsWith("data:text/html;charset=utf-8,"));
  return decodeURIComponent(url.slice("data:text/html;charset=utf-8,".length));
}

test("the startup window says what it waits for at once", () => {
  assert.equal(splashLine(0), "Starting the local service…");
  assert.equal(splashLine(14_999, { firstStart: true }), "Starting the local service…");
});

test("after a while it says it is still starting, and on a first start what that is", () => {
  assert.equal(splashLine(15_000, { firstStart: true }), "First start: preparing the database…");
  assert.equal(splashLine(15_000, { firstStart: false }), "Still starting the local service…");
});

test("after a minute it says why a start can be slow", () => {
  for (const firstStart of [true, false]) {
    const line = splashLine(60_000, { firstStart });
    assert.match(line, /^Still starting/);
    assert.match(line, /antivirus/);
  }
  assert.equal(splashLine(600_000), splashLine(60_000), "and stays with that");
});

test("the page carries the line, and nothing that runs", () => {
  const page = pageOf(splashPage("Starting the local service…"));

  assert.ok(page.includes('<div class="line">Starting the local service…</div>'));
  assert.ok(!/<script/i.test(page));
  assert.match(page, /prefers-color-scheme: dark/);
  assert.match(page, /prefers-reduced-motion/);
});

test("the page has no bar: the moving mark is the loader (D121)", () => {
  const page = pageOf(splashPage("x"));

  assert.ok(!page.includes(".bar"));
  assert.ok(page.includes('class="mark wave"'));
});

test("while the window holds a failed start's question its mark is still", () => {
  const page = pageOf(splashPage("Part of Saba Center is missing.", { still: true }));

  assert.ok(page.includes('<span class="mark"><i></i>'));
  assert.ok(!page.includes("mark wave"));
  assert.ok(page.includes('<div class="line">Part of Saba Center is missing.</div>'));
});

test("a line is text, never markup", () => {
  const page = pageOf(splashPage("<b>& more</b>"));

  assert.ok(page.includes("&lt;b&gt;&amp; more&lt;/b&gt;"));
  assert.ok(!page.includes("<b>"));
});
