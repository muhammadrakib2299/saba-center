# lessons — what each fix taught

One section per item in `todo.md`, written when the item is done: what was true, what was
assumed, and what to do differently next time.

## 1. Chrome cleanup

- **Check the premise before building the fix.** The report asked to replace "continuously
  spawning Chrome instances, one per account" with headless Chromium. Watching the process tree
  through a real import and health scan showed the app starts **no process at all**; the 24
  `chrome.exe` on the machine were **one** Chrome window the operator opened from the taskbar.
  Building the asked-for per-account browser would have added a heavy dependency to fix nothing,
  against a deliberate decision (TECHNOLOGY.md: *headless-browser automation — not used*).
- **One Chrome window is twenty-odd processes.** Renderers per site, GPU, network, utilities,
  crash handler. In Task Manager that reads as a leak; it is how Chrome is built.
- **Find the parent before blaming a process.** The useful question about a running `chrome.exe`
  is who started it — here `explorer.exe`, i.e. a person. A browser the app launched would have
  had the app's Python as its parent.
- **`wmic` is gone on this Windows 11 build.** A check written as `wmic … 2>/dev/null | grep …`
  prints nothing and *looks* like "nothing found". Use PowerShell's `Get-CimInstance` or the
  Toolhelp32 API, and never hide the error of the tool doing the checking.
- **Mirror a deletion; do not edit what the other branch deleted.** `main` had already removed
  `.design-sync/`. Removing the same files on `dev` merges cleanly; fixing them on `dev` instead
  (the obvious "add a `finally`") would have been a modify/delete conflict for nothing.
- **For the record, should UI checks come back:** a Playwright script must close its browser in a
  `finally`. The deleted checks called `browser.close()` only on the success path.
