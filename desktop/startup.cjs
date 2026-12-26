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
 *    one offers *Keep waiting* first. One that answers with an error is said as that.
 * 3. What it said is written down in `desktop.log`, beside the console's file, for a start
 *    that left nothing else (`writeDown`).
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
 * as `.1`. Returns `{ fd, file, error }`: `fd` is the descriptor to hand the server, or null when
 * the folder or the file cannot be made, in which case the start goes on without it, as it
 * always did, and `error` says why. Never throws.
 */
function openConsoleLog(logsDirectory) {
  const file = path.join(logsDirectory, CONSOLE_LOG);
  try {
    fs.mkdirSync(logsDirectory, { recursive: true });
    try {
      fs.renameSync(file, `${file}.1`);
    } catch {
      // No earlier start, or its file cannot be moved: this start's is written over it.
    }
    return { fd: fs.openSync(file, "w"), file, error: null };
  } catch (error) {
    return { fd: null, file, error };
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

/*
 * A start the server refuses in words of its own (2026-11-25, D241; install review, installer
 * A11): data a newer Saba Center wrote, which this one must not touch, or a copy before an update
 * that could not be made. The window guessed at an antivirus over it. The command line says a
 * refusal as one line, `error [code]: message` (`cli.main`), and stops; the message is for the
 * person, so it leads, and no guess stands beside it.
 */
const REFUSAL = /^error \[[\w.-]+\]: (.+)$/;

/** The server's own words for why it would not start: the message of the last refusal among
 *  the console's last lines, or null when it said none. */
function whatItSaid(lines) {
  for (let i = lines.length - 1; i >= 0; i -= 1) {
    const refusal = REFUSAL.exec(lines[i]);
    if (refusal) return refusal[1];
  }
  return null;
}

/** Why a file could not be made, as Windows says it: EACCES, EPERM, ENOSPC and the like. */
function reasonOf(error) {
  return (error && (error.code || error.message)) || "no reason was given";
}

/** A Windows crash ends a program with a status, 0xC0000005 and the like: said in hex too,
 *  which is how it is looked up. */
function howItEnded({ code, signal }) {
  if (signal) return `It was ended (${signal})`;
  if (typeof code === "number" && code >= 0x10000000) {
    return `It ended with code ${code} (0x${code.toString(16).toUpperCase()})`;
  }
  return `It ended with code ${code ?? "unknown"}`;
}

/**
 * What a dialog says about a start that did not finish, or a server that stopped later.
 *
 * `ending` is one of:
 *   { kind: "launch", error }       the server could not be started at all
 *   { kind: "exit", code, signal }  it stopped before it answered
 *   { kind: "timeout" }             it has not answered within the wait
 *   { kind: "unhealthy", status }   it answers, with an error; `lately`, only since a moment
 *   { kind: "stopped", code, signal } it stopped while the app was open
 *   { kind: "other", error }        anything else before it started
 *
 * `lines` are the console's last lines, and `notKept` is `openConsoleLog`'s answer when it
 * could not open the file, else null.
 *
 * Returns `{ type, title, message, detail, choices, buttons }`: `choices` are the names the
 * window acts on (`LABELS`), and `buttons` their words, in the same order. A server still
 * running is a warning; the rest are errors.
 */
function whyItDidNotStart(ending, { executable, logs, lines = [], notKept = null }) {
  // A console that could not be kept is not a server that wrote nothing (install review,
  // second pass): what it wrote went nowhere, and an antivirus is no more likely than before.
  const said =
    lines.length > 0
      ? `\n\nThe last lines it wrote:\n${lines.join("\n")}`
      : notKept
        ? "\n\nWhat it wrote could not be kept, so none of it is shown here: " +
          `${notKept.file} could not be written (${reasonOf(notKept.error)}).`
        : "";
  const where = `\n\nIts logs are in:\n${logs}`;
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
    case "exit": {
      const refusal = whatItSaid(lines);
      if (refusal !== null) {
        // Its first sentence is what happened; the rest is what to do.
        const [first, ...rest] = refusal.split(/(?<=\.)\s+/);
        words = {
          message: first,
          detail: `${rest.length > 0 ? `${rest.join(" ")}\n\n` : ""}${howItEnded(ending)}.${where}`,
        };
        break;
      }
      let how;
      if (lines.length > 0) {
        how =
          `${howItEnded(ending)}. If the lines below say that a file is missing or could ` +
          "not be loaded, an antivirus may have removed or blocked part of Saba Center: " +
          "allow it there, or install Saba Center again.";
      } else if (notKept) {
        how = `${howItEnded(ending)}.`;
      } else {
        how =
          `${howItEnded(ending)} and wrote nothing. An antivirus may have stopped it: ` +
          "allow Saba Center there, or install it again.";
      }
      words = {
        message: "Saba Center's local service stopped while it was starting.",
        detail: how + said + where,
      };
      break;
    }
    case "timeout":
      words = {
        message: "Saba Center's local service has not answered for two minutes.",
        detail:
          "It is still running. A first start, or the first after an update, can take " +
          "longer while an antivirus scans the new files: you can keep waiting. Try again " +
          "and Close stop it where it is, which may be part-way through updating its data." +
          said +
          where,
        choices: ["wait", "folder", "again", "close"],
      };
      break;
    case "unhealthy":
      // It is listening, so it started: no antivirus and no wait. What fails is in its own log,
      // as a request that raised is logged there (`api.unhandled`), and not on its console.
      words = {
        message: "Saba Center's local service started, but answers with an error.",
        detail:
          (ending.lately
            ? `It is running, and its last answer was error ${ending.status}. You can keep ` +
              "waiting: it may still become ready. Why"
            : `It is running, and asked whether it is ready it answered with error ${ending.status} ` +
              "each time. Why") +
          " is written in its own log, app.jsonl, in the folder below." +
          said +
          where,
        choices: ending.lately ? ["wait", "folder", "again", "close"] : undefined,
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
    type: ending.kind === "timeout" || ending.lately ? "warning" : "error",
    title: words.title || "Saba Center could not start",
    message: words.message,
    detail: words.detail,
    choices,
    buttons: choices.map((choice) => (words.buttons && words.buttons[choice]) || LABELS[choice]),
  };
}

/*
 * What the window said about a start, written down (2026-11-25, install review, second pass).
 *
 * A server that could not be started at all, a start that failed before there was a server,
 * and one that did not answer in two minutes left no reason anywhere on disk: the server never
 * ran, or never got as far as `app.jsonl`, the console's file began empty at this start, and the
 * dialog's words were written nowhere. Support asking for the log folder after an antivirus
 * blocked the program found an empty file. So every ending the window says is added to
 * `desktop.log`, beside the server's logs: when, how it ended, and what the person was told.
 */
const DESKTOP_LOG = "desktop.log";

/** How large `desktop.log` grows before it is moved aside as `.1`, as the console's file keeps
 *  the start before. An ending is a few kilobytes at most, so this keeps dozens. */
const DESKTOP_LOG_BYTES = 256 * 1024;

/** How a start ended, in one line for `desktop.log`: its kind, and the code, path, status or
 *  error that goes with it. */
function inOneLine(ending, executable) {
  switch (ending.kind) {
    case "launch":
      return `launch ${reasonOf(ending.error)} ${(ending.error && ending.error.path) || executable}`;
    case "exit":
    case "stopped":
      return `${ending.kind} code ${ending.code ?? "unknown"}${ending.signal ? ` signal ${ending.signal}` : ""}`;
    case "unhealthy":
      return `unhealthy status ${ending.status}`;
    case "other":
      return `other ${(ending.error && ending.error.stack) || reasonOf(ending.error)}`;
    default:
      return ending.kind;
  }
}

/**
 * Add how a start ended (`ending`) and what the person was told (`words`, from
 * `whyItDidNotStart`) to `desktop.log` in `logsDirectory`. A file grown past
 * `DESKTOP_LOG_BYTES` is moved aside as `.1` first. Returns the file, or null when it could not
 * be written, which changes nothing about the question. Never throws.
 */
function writeDown(logsDirectory, ending, words, { executable = "", now = () => new Date() } = {}) {
  const file = path.join(logsDirectory, DESKTOP_LOG);
  // The words under their line, indented: a detail has blank lines of its own, and each entry
  // still begins where its time is.
  const told = [words.title, words.message, words.detail]
    .join("\n")
    .split("\n")
    .map((line) => (line === "" ? "" : `  ${line}`))
    .join("\n");
  const entry = `${now().toISOString()} ${inOneLine(ending, executable)}\n${told}\n\n`;
  try {
    fs.mkdirSync(logsDirectory, { recursive: true });
    try {
      if (fs.statSync(file).size >= DESKTOP_LOG_BYTES) fs.renameSync(file, `${file}.1`);
    } catch {
      // None yet, or it cannot be moved aside: it is added to as it is.
    }
    fs.appendFileSync(file, entry, "utf8");
    return file;
  } catch {
    return null;
  }
}

/*
 * What the startup window says while it waits (2026-11-25, install review, startup A9).
 *
 * It said "Starting…" and nothing else for as long as the server took, which may be up to two
 * minutes: a first start runs every migration, and an antivirus scans a bundle it has never
 * seen. One line that never changed looked like an app that had hung. Now it says what it waits
 * for, then that it still is, and after a minute why that can be slow.
 */
function splashLine(elapsedMs, { firstStart = false } = {}) {
  if (elapsedMs >= 60_000) {
    return "Still starting. An antivirus scanning the new files can slow the first start after an install or an update.";
  }
  if (elapsedMs >= 15_000) {
    return firstStart ? "First start: preparing the database…" : "Still starting the local service…";
  }
  return "Starting the local service…";
}

function asText(line) {
  return line.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

/**
 * The startup window's page, saying `line`: the name and the moving mark (D121) in the app's
 * own colours, light or dark as Windows is set. Static HTML from a data URL: no script runs in
 * it and nothing is fetched, so a new line is a new page. `still` stops the mark, for a start
 * that did not finish, whose question the window holds.
 */
function splashPage(line, { still = false } = {}) {
  const html = `<!doctype html><html><head><meta charset="utf-8"><title>Saba Center</title>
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
  .line { max-width:340px; font-size:13px; line-height:1.45; text-align:center; color:var(--muted); }
</style></head><body>
  <div class="name"><span class="mark${still ? "" : " wave"}"><i></i><i></i><i></i><i></i></span>Saba Center</div>
  <div class="line">${asText(line)}</div>
</body></html>`;
  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
}

module.exports = {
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
};
