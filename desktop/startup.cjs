/*
 * A start that does not finish says why, and what can be done (2026-11-25, install review,
 * startup A3).
 *
 * The window started its server with nowhere for its console to go. What the server says when
 * it cannot start went nowhere with it: a part of it missing or blocked, a migration that
 * failed, the port taken, the traceback of a start that raised. The person was told a code,
 * "exited unexpectedly (code 1)", under "Saba Center stopped", about an app that had never
 * started, and the app closed. Nothing was left on disk for the owner or support to read, and
 * there was no way on but to open it again and see the same.
 *
 * Now:
 *
 * 1. The server's console is kept in `data\logs\backend-console.log`, and the one before it as
 *    `backend-console.log.1`. It holds what never reaches the app's own log, `app.jsonl`: a part
 *    that could not be loaded, a traceback from before that log was set up, uvicorn's own lines.
 * 2. A start that fails says why in a sentence, with the last lines that file holds and where
 *    it is, and offers *Open log folder*, *Try again* and *Close*. A server that could not be
 *    started at all is a part missing or blocked, which on a new install is most often an
 *    antivirus. A server that has not answered in two minutes may still be working, so that
 *    one offers *Keep waiting* first.
 *
 * No Electron in here, so `node --test` can hold it (`startup.test.cjs`).
 */
const fs = require("node:fs");
const path = require("node:path");

/** In the server's log folder, beside `app.jsonl`. */
const CONSOLE_LOG = "backend-console.log";

/** What the person can do, by the name the window acts on. */
const LABELS = Object.freeze({
  wait: "Keep waiting",
  folder: "Open log folder",
  again: "Try again",
  close: "Close",
});

/** How many of the file's last lines a dialog shows, and how much of each. */
const LINES = 15;
const LINE_LENGTH = 240;

/**
 * The file the server's console is written to, opened for a new start: the one before is kept
 * as `.1`. The descriptor to hand the server, or null when the folder or the file cannot be
 * made, in which case the start goes on without it, as it always did. Never throws.
 */
function openConsoleLog(logsDirectory) {
  try {
    fs.mkdirSync(logsDirectory, { recursive: true });
    const file = path.join(logsDirectory, CONSOLE_LOG);
    try {
      fs.renameSync(file, `${file}.1`);
    } catch {
      // No earlier start, or its file cannot be moved: this start's is written over it.
    }
    return fs.openSync(file, "w");
  } catch {
    return null;
  }
}

/** The last lines of `file` that say something, each cut to a length a dialog can show. An
 *  empty list when there is no file or nothing in it. Never throws. */
function lastLines(file, count = LINES) {
  let text = "";
  try {
    const fd = fs.openSync(file, "r");
    try {
      const size = fs.fstatSync(fd).size;
      const length = Math.min(size, 32 * 1024);
      const buffer = Buffer.alloc(length);
      fs.readSync(fd, buffer, 0, length, size - length);
      text = buffer.toString("utf8");
      // A read that began inside the file began inside a line: that line is not whole.
      if (length < size) text = text.slice(text.indexOf("\n") + 1);
    } finally {
      fs.closeSync(fd);
    }
  } catch {
    return [];
  }
  return text
    .split(/\r?\n/)
    .map((line) => line.trimEnd())
    .filter((line) => line.trim() !== "")
    .slice(-count)
    .map((line) => (line.length > LINE_LENGTH ? `${line.slice(0, LINE_LENGTH - 1)}…` : line));
}

function howItEnded({ code, signal }) {
  if (signal) return `It was ended (${signal})`;
  return `It ended with code ${code ?? "unknown"}`;
}

/**
 * What a dialog says about a start that did not finish, or a server that stopped later.
 *
 * `ending` is one of:
 *   { kind: "launch", error }       the server could not be started at all
 *   { kind: "exit", code, signal }  it stopped before it answered
 *   { kind: "timeout" }             it has not answered within the wait
 *   { kind: "stopped", code, signal } it stopped while the app was open
 *   { kind: "other", error }        anything else before it started
 *
 * Returns `{ type, title, message, detail, choices, buttons }`: `choices` are the names the
 * window acts on (`LABELS`), and `buttons` their words, in the same order. A server still
 * running is a warning; the rest are errors.
 */
function whyItDidNotStart(ending, { executable, logs, lines = [] }) {
  const said = lines.length > 0 ? `\n\nThe last lines it wrote:\n${lines.join("\n")}` : "";
  const where = `\n\nIts log is in ${logs}`;
  let words;
  switch (ending.kind) {
    case "launch": {
      const code = (ending.error && ending.error.code) || "UNKNOWN";
      words =
        code === "ENOENT"
          ? {
              message: "Part of Saba Center is missing.",
              detail:
                `Its local service is not there:\n${executable}\n\n` +
                "An antivirus may have moved it to quarantine. Restore it from there and " +
                "allow it, or install Saba Center again.",
            }
          : {
              message: "Part of Saba Center was blocked.",
              detail:
                `Windows did not let Saba Center start its local service (${code}):\n` +
                `${executable}\n\n` +
                "An antivirus often blocks a program it does not know yet. Allow it there, " +
                "or install Saba Center again.",
            };
      words.detail += where;
      break;
    }
    case "exit":
      words = {
        message: "Saba Center's local service stopped while it was starting.",
        detail:
          (lines.length > 0
            ? `${howItEnded(ending)}. If the lines below say that a file is missing or could ` +
              "not be loaded, an antivirus may have removed or blocked part of Saba Center: " +
              "allow it there, or install Saba Center again."
            : `${howItEnded(ending)} and wrote nothing. An antivirus may have stopped it: ` +
              "allow Saba Center there, or install it again.") +
          said +
          where,
      };
      break;
    case "timeout":
      words = {
        message: "Saba Center's local service has not answered for two minutes.",
        detail:
          "It is still running. A first start, or the first after an update, can take " +
          "longer while an antivirus scans the new files: you can keep waiting." +
          said +
          where,
        choices: ["wait", "folder", "again", "close"],
      };
      break;
    case "stopped":
      words = {
        title: "Saba Center stopped",
        message: "Saba Center's local service stopped.",
        detail: `${howItEnded(ending)} while the app was open.${said}${where}`,
        buttons: { again: "Start again" },
      };
      break;
    default:
      words = {
        message: "Something stopped Saba Center before its local service started.",
        detail: `${(ending.error && ending.error.message) || "No reason was given."}${where}`,
      };
  }
  const choices = words.choices || ["folder", "again", "close"];
  return {
    type: ending.kind === "timeout" ? "warning" : "error",
    title: words.title || "Saba Center could not start",
    message: words.message,
    detail: words.detail,
    choices,
    buttons: choices.map((choice) => (words.buttons && words.buttons[choice]) || LABELS[choice]),
  };
}

module.exports = { CONSOLE_LOG, LABELS, lastLines, openConsoleLog, whyItDidNotStart };
