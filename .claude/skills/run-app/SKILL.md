---
name: run-app
description: Use when Saba Center has to be started, driven or looked at to prove a change (start.bat, the server, the sign-in screen, a page in a browser), or when asked to run or launch the app from this repository.
---

# Run the app without touching the operator's

The app in this folder may be the operator's working copy: its `data/` holds their database and
vault, and its port (8765) may be in use by them. A check runs on a **scratch copy**.

## The scratch run

1. Copy the working tree's tracked files into a folder outside the repository (the session's
   scratch folder), keeping the folders. `.venv`, `node_modules` and `data` are not copied.
2. Start that copy's `start.bat` with these in the environment:

   | Variable | Value | Why |
   |---|---|---|
   | `TGSELL_PORT` | `8791` (any free port) | a port of its own |
   | `TGSELL_RUN_AS_ADMIN` | `false` | no Windows prompt |
   | `TGSELL_TOOLS_AUTOSETUP` | `false` | no download of the tools |
   | `TGSELL_OPEN_DESKTOP_APP` | `false` | no app window |

   Give `cmd.exe /d /c` the absolute path of the `.bat`. The first start installs everything and
   takes minutes; later starts take under a minute.
3. It is up when `curl.exe -s --noproxy '*' http://127.0.0.1:8791/api/v1/health` answers 200.
   PowerShell's `Invoke-WebRequest` goes through the system proxy and is no proof either way.
4. While the sign-in server is closed the copy starts in local mode (D261): the first person on
   its empty data folder becomes the owner, with a made-up email and a password typed twice.
   Use made-up values and never a real account's.
5. Stop it with that copy's `start.bat stop` on the same port, and check the port is free.

## Rules

- Stop only what you started. If something else holds a port, say what holds it
  (`netstat -ano`), and leave it alone.
- Never replace or edit the repository's `start.bat` while a window it opened is still open.
- Nothing in the run connects a real Telegram account, a buyer or a proxy.
- A browser tool may leave `.playwright-mcp/` in the folder it was started from: remove yours.
- Report what was seen, with the lines the launcher printed, and say what was not tried.
