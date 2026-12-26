# Windows desktop installer

The desktop installer is built from the repository: on a Windows PC by one command
(`python scripts/build_installer.py`), or by GitHub Actions. A user who downloads the installer
does not need a source checkout, Python, or Node.js.

## What the installer contains

- An Electron window that hosts the existing React interface.
- The FastAPI backend, Python runtime, database migrations, and built interface, bundled as a
  local Windows backend executable.
- An NSIS installer that makes a Start-menu and a desktop shortcut. It does not ask about them,
  and every run of an installer makes them again, so a desktop shortcut deleted by hand comes
  back with the next update.

The installer installs Saba Center for the Windows user who runs it, in that user's own
programs folder unless another is chosen, and does not ask who it is for (**D241**): each
Windows user's data, sign-in and vault are their own either way, and installing for everyone
only brought a UAC prompt. It still asks while a copy installed for all users is there, with
that copy chosen, so that going on replaces it; *Only for me* would put a second copy beside it,
and both would open the same data.

The backend listens only on `127.0.0.1` on an available local port. It is started with the
desktop window and stopped when the app exits. It does not run as a public website or accept
remote network connections.

The port is the same at every start, because the app's page keeps what a person chose under its
address: the first free one from 18765 to 18864, written in `desktop-port` beside the data
folder and asked for again each time (**D239**). Only when every one of those is taken does the
window ask Windows for any free port.

## What the person sees

From the download to the app, in the order it comes; each part is said in full further down.

1. **Windows protected your PC.** The installer is not signed, so SmartScreen stops it before
   its first page and shows only *Don't run* until *More info* is chosen; then *Run anyway*.
   The release's notes on GitHub say so first (**D242**). Where Windows 11's Smart App Control
   is on, it may refuse an unsigned program outright, which only a signature answers (H-60).
2. **The folder to install into**, the Windows user's own programs folder unless another is
   chosen. The installer does not ask who it is for, unless a copy installed for all users is
   there (**D241**). Its last page offers to open Saba Center. It is in English whatever
   Windows' language, as the app is (**D241**).
3. **Saba Center · Starting** while the service comes up (**D121**, **D239**), then the sign-in
   with the Saba MoBeLa account. The first start downloads nothing. Account Lab's tools
   (**D95**) are fetched by `start.bat` alone, and the installed app needs none of them: the
   portable Chromium is the window `start.bat` opens, where the installed app's is Electron's,
   and the others are for Account Lab, the site's page since **D236**.
4. **The data** stays in `%LOCALAPPDATA%\Saba Center\data\` (`TG Sell Automations` until
   0.2.4: a folder under the old name is moved, whole, the first time a copy that knows the
   new one starts, and the paths the database holds follow it; **D251**). An update keeps it, and
   copies the database before it migrates it; an uninstall asks whether to delete it, and No is
   the answer Enter gives (**D241**).

## User data location

The app stores its database, Telegram account files, vault, backups, and logs under:

```text
%LOCALAPPDATA%\Saba Center\data\
```

The folder keeps its old name on purpose: the product is Saba Center since 2026-11-13, and an
installed copy must find the data it already has (**D116**). The installer is now
`Saba-Center-Setup-<version>.exe`, and the app opens on a small *Saba Center · Starting* window
while its server comes up (**D121**), which says what it waits for, and after a while that it
still is (**D239**).

This is deliberately separate from the installed program. An update keeps it, and so does an
uninstall unless the person says otherwise: the uninstaller asks *Also delete Saba Center's
data from this PC?*, naming the folder and what is in it, with No as the answer Enter gives,
and when it is kept says where it stays (**D241**). The folder it names is the one that holds
the database, `data\app.db`, as the app itself chooses between the two names; where a folder
under the app's other name is there as well, it names both, the data folder first, says that
Yes deletes both, and names both again when they are kept or could not be deleted whole
(**D253**). A silent uninstall keeps it without asking,
unless it is run with electron-builder's flag for deleting an app's data, as a script clearing a
PC that is handed on would run it: `"Uninstall Saba Center.exe" /S --delete-app-data`, from the
folder Saba Center is installed in, deletes the folder without asking, silent or not. An
installer run with `--delete-app-data` passes the flag to the uninstaller of the copy it
replaces (for copies from `0.2.2+` on), so it starts on no data.
While another copy stays installed, one for all users beside one for this Windows user, nothing
is offered and the flag deletes nothing: both open this same folder, so the uninstaller says the
data was kept because the other copy uses it, and the question comes when the last copy goes.
electron-builder's `deleteAppDataOnUninstall` stays off: it deletes `%APPDATA%\Saba Center` and
`%APPDATA%\tg-sell-automations-desktop`, which the app does not use, and cannot reach this
folder. The vault's pepper in Windows' Credential Manager (`tg-sell-automations`) is left either
way: without the data it protects nothing, and a vault made here later takes it up again.
Settings are changed in the app (App settings → Site Settings; the proxy account on
Connects → Proxy) and kept in that folder's database. There is no `.env`, here or in the
project folder (**D101**): the wrapper hands the app its data folder, its port and that it is
the installed app (`TGSELL_WINDOW_SHELL`) through the process environment, and nothing reads a
file.

Back up that data directory securely. It can contain sensitive account and credential data;
do not put it in a shared folder or cloud-synced location.

**The logs are in `data\logs`**: the app's own log, `app.jsonl`, and the service's console,
`backend-console.log`, with the start before it as `backend-console.log.1` (**D239**). The
console holds what never reaches the app's log: a part of the app that could not be loaded, a
traceback from before the log was set up. A start that does not finish says why in a sentence
(a part missing or blocked, which on a new install is most often an antivirus; the service
stopping while it started; a service that answers with an error, which points to `app.jsonl`; no
answer within two minutes), with the console's last lines, and offers *Open log folder*, *Try
again* and *Close*; when the service is still running after two minutes without an answer, or
its errors had only just begun, *Keep waiting* comes first. What it said is written down in `desktop.log` beside them,
for a start that left nothing else: a service blocked before it ran, or one that never answered.
Those files are what support asks for: App settings → Site Settings → Diagnostics shows the data
folder and the log folder, each to copy, and opens the log folder with `app.jsonl` chosen.

**Closing the window is a stop that was asked for.** When the app quits, the wrapper first
writes `worker.stop-asked` into that folder. The next start reads the file, removes it, and
gives whatever was running — an import, a clear — its attempt back, so closing the app during
a long job does not count against it (**D105**). If the service had already died by itself
the file is not written: that is a crash, and it counts. Then the wrapper asks the service to
stop, the way Ctrl+C stops it, and gives it up to sixteen seconds: five for requests still open,
then ten for the background work, time for a running task to finish, and a second for the
service to end. Only a service still running after that is ended outright (**D238**). Windows shutting
down, restarting or signing out with the app open closes it the same way. An installer run
over an open copy says that background work stops, and that Cancel leaves the app open and
installs nothing; on OK it closes it, and writes the same file if the service was still
running. Not an install for all users, which the installer makes only over a copy for all users
when that is chosen again, or with `/allusers`: there Windows' elevated installer closes the
open copy without the box, through that copy's own uninstaller, and the file, written only if
the service was running and that folder exists, goes into the data folder of the account that
was elevated, which may not be this Windows user's (**D238**). Where PowerShell may not run,
that uninstaller sees only its own account's programs, and does not close a copy another
Windows user has open.

The service holds `serve.lock` in that folder while it runs, so a second one cannot start on
the same data. The lock is the system's and goes with the process however it ends, so the file
a stopped service leaves behind never keeps the next start from running (**D238**).

**An update keeps a copy of the database before it changes it** (**D241**). The first start
after an update that brings new migrations writes `data\app.pre-<revision>.db`, the database as
it was, named for the revision it was at, and only then migrates. One copy is kept at a time;
the next such update replaces it, and it goes at the first start once two weeks have passed, overwritten first as
the backups' plaintext copies are: it is the database as plain as `app.db`, with what was deleted
since. If a migration fails, that copy is the data from before it, and the log names it
(`schema.upgrade_failed`). It holds the vault as it was, so a new recovery key is put on it too
(**D245**): the old key opens it no more than the live data. A copy that cannot be made, on a
full disk for one, stops the start before anything is changed, and the window says why. **An
older Saba Center does not open data a newer one wrote**, from the first release after 0.2.1
on: installed over it, it stops at its start, changes nothing, and the window says *This PC's
data was written by a newer Saba Center* and where to get the newest. Both are the service's own
words, which the window shows in place of its guess at an antivirus. 0.2.1 and earlier have no
such refusal: installed over data a later build migrated, they still stop with alembic's
traceback.

## The window

**The window is the wrapper's own** (**D237**). It keeps Windows' title bar, with minimise,
maximise and close, from the sign-in onwards, and close asks *Exit Saba Center?*. What is
`start.bat`'s is not offered here: taking the frame off, with one × in the top bar that stops
everything; *Start with Administrator rights*, which only `start.bat` reads; and *Restart as
Administrator*, which restarts the app through `start.bat`. A `start.bat` server running from a
copy of the code on the same PC leaves this window alone as well: it looks for its own window by
its exact title and passes over one made by `Saba Center.exe`.

**The window reaches only the app** (**D240**). It has no menu, so nothing appears on Alt and
there is no *Reload*, and the developer tools cannot be opened on its pages (`devTools` is off
in the installed app). Ctrl+Plus, Ctrl+Minus and Ctrl+0 still zoom the page, which the window
does itself. Chromium's `--remote-debugging-port` and `--remote-debugging-pipe`, which no fuse
covers, are taken off the installed app's command line as it starts, so that a debugger should
find nothing to attach to: read from Electron's sources, not yet tried on a Windows build. A page goes only to the app's own address, by a link or by a redirect:
somebody else's site opens in the person's own browser, and so does Help's *API reference*,
which is center.sabamobela.com's: a browser not signed in there is asked to sign in, and taken
on to the reference after. A page may write to the clipboard, as every copy button does, and is
given nothing else it asks for. The program is packed with Electron's fuses flipped as the
clients' program's are (`desktop/scripts/after-pack.cjs`): it cannot be run as a plain Node,
takes no `NODE_OPTIONS` and no `--inspect`, runs only its own `app.asar`, and keeps its cookies
encrypted for the Windows user.

## Installs and upgrades

The Electron `appId` in `desktop/package.json`, `com.tgsell.automations`, keeps its old name,
as the data folder does (**D116**). The installer files an install under a key made of it,
`HKCU\Software\0c17b599-1635-5fd7-9f14-6663eae769ca` and the uninstall entry of the same name,
and the next installer finds the copy it replaces by that key. The shortcuts carry the appId as
their AppUserModelID, and the window takes the same, so a pinned Saba Center is the one that
runs (**D240**). If the appId is ever changed, set `nsis.guid` to
`0c17b599-1635-5fd7-9f14-6663eae769ca` beside it, or the next installer puts a second Saba
Center beside the first.

## Restore a backup with the installed app

The app writes an encrypted backup set every hour into `data\backups`: three files with one
stamp, which open with the recovery key or an owner's password. On a new PC, or after the data
folder was lost, the installed app restores one with the program it already carries: the
backend, `tgsell-backend.exe`, runs a command when it is given one, as `tgsell` does in a source
install, and serves when the window starts it with none (the vault review's A5, 2026-11-25).
With the app closed, in PowerShell:

```powershell
$env:TGSELL_DATA_DIR = "$env:LOCALAPPDATA\Saba Center\data"
& "$env:LOCALAPPDATA\Programs\Saba Center\resources\backend\tgsell-backend.exe" backup --restore "D:\from-backup\app-<stamp>.db.enc" --to "$env:TGSELL_DATA_DIR\app.db"
```

That is one of the steps, not all of them: a new PC must not be signed in on first, the vault
archive is restored and unpacked too, and the first sign-in after is an owner's. The whole
procedure, and what each refusal means, is `docs/OPERATIONS.md` §5, *Restore on a replacement
PC*.

## Build an installer on a Windows PC

```powershell
python scripts/build_installer.py
```

It writes `release/Saba-Center-Setup-<version>.exe` and prints the file's size and SHA-256.
Since 2026-11-24 it also writes `release/Saba-Center-Setup-<version>.exe.manifest.json` (`scripts/release_manifest.py`, D212): app, version, platform, channel, size, SHA-256 and commit, the file the website's *Desktop apps* page imports a build from.
Since 2026-11-19 this is the way that does not depend on anybody's GitHub account. The steps
are the workflow's, in the same order, and a test holds what the two run together
(`tests/test_the_installer_is_built_the_same_way_twice.py`): PyInstaller's arguments, the start
of the bundle, the window's tests and the rule for a version. Until 2026-11-25 it held only the
first of them, and the workflow, which published 0.2.1, neither started the bundle nor ran the
window's tests (**D242**).

**The version is the app's.** The installer carries the version `app/server/__init__.py` and
`desktop/package.json` both say, and the build stops when the two differ (**D242**). The app
tells its `/api/v1/health`, Site Settings, the hub and the website's list of installations that
number, so an installer named for any other would install a Saba Center that says the old one.

What the PC needs:

- **Node 22** (20.19 or later builds too).
- **A Python from 3.12 to 3.14**, the range the app itself runs on. The script may be started
  by any Python 3 and looks for one in that range: the one running it, then `py -3.12`, then
  one `uv` knows (`uv python install 3.12` fetches it without touching the system's Python).
  Nothing is installed into that Python; the packages go into `.tools/installer-venv`.

What it does:

1. Builds the interface (`app/web/dist`).
2. Makes the server, its Python and that interface one folder with PyInstaller
   (`dist/tgsell-backend`).
3. **Starts that folder and asks it whether it is healthy**, and which version it is, as the
   desktop window does: told, as the window tells it, that it is the installed app's
   (`TGSELL_WINDOW_SHELL`), so it starts as an installed copy does and not as `start.bat`'s
   server, in a data folder of its own that is thrown away afterwards. A bundle that cannot
   start, or says another version, stops the build here with the last it said; the PC's own
   installation in `%LOCALAPPDATA%` is not opened by this.
4. Runs the window's own tests (`DESKTOP_TESTS` in the script), then wraps it with Electron and
   NSIS, flipping the program's Electron fuses as it is packed (**D240**).
5. **Reads the fuses of the program electron-builder packed**, `release/win-unpacked/Saba
   Center.exe`, back from the program itself, and stops unless each is as
   `desktop/scripts/after-pack.cjs` flips it. Then **starts it**, as a person starts it but with
   a `%LOCALAPPDATA%` of its own, and asks the server it starts whether it is healthy, which
   version it is, and whether it serves the app's page, on the port the window wrote down; then
   ends it and everything it started, and removes that folder. This is what step 3 cannot reach:
   the fuses, the `main.cjs` the program loads from its `app.asar`, where it finds its server
   and what it starts it with. A window opens for a few seconds while it runs.

Four switches: `--version 0.2.3` stops the build unless 0.2.3 is the version both files say;
`--keep-modules` leaves a `node_modules` folder that is already there alone, which saves the
minutes `npm ci` takes on a PC that built yesterday; `--prove-only` does step 3 alone, on the
`dist/tgsell-backend` step 2 made, and `--prove-window` step 5 alone, on the
`release/win-unpacked` step 4 made, which is how the workflow runs them.

**The installer is not signed.** Windows SmartScreen will say it does not recognise the
publisher, and a person has to choose *More info → Run anyway*. That stays so until a
code-signing certificate is bought and named in `desktop/package.json`.

**The icon** is `desktop/build/icon.ico`: the four squares of the mark on a light tile, drawn
at every size Windows asks for by `scripts/make_desktop_icon.py`. The same script draws the
installer's two pictures (**D241**): `installerSidebar.bmp`, the panel beside the installer's
last page and the uninstaller's first and last, and `installerHeader.bmp`, the corner of the
pages between, both named in the `nsis` block of `desktop/package.json`. Without them
electron-builder shows NSIS's own blue panel. Run that script again only when the mark
changes; the test above fails if the files and the script disagree.

## Check a new installer by hand

The tests run the interface in a browser and the server in Python. What only the installed
window can show is checked by hand, on a Windows PC whose `%LOCALAPPDATA%\Saba Center`
folder has been moved aside, so the first run is a first run:

1. Install, open, and sign in. *Save your recovery key* shows a key.
2. **Copy** it, and paste it somewhere: it is the key on the screen.
3. **Download** it. A Save dialog opens, the file is `saba-center-recovery-key.txt` and says
   what it is and to keep it offline, and the line under the key says to move it off the PC.
4. **Print** it. The print window opens, and the printout is the key and its four lines, with
   nothing of the app. Look at the paper: the line under the key only knows when the browser
   refused to print, not that a page came out (D244).
5. Close the window before *Continue*: the question is *Your recovery key has not been saved*,
   with Cancel first. Choose *Exit*. Open the app again and sign in:
   *Recovery key not saved* comes before the PIN. *Make a new recovery key*, with the password,
   shows a new key on the same screen; *I saved that one somewhere safe* goes on without one.
6. **Restore with the installed program.** Let an hour's backup be written, or press *Back up
   now* on Settings, then close the app. In PowerShell, with `TGSELL_DATA_DIR` set to an empty
   scratch folder (never the live one), run `tgsell-backend.exe backup --restore` on the newest
   `app-<stamp>.db.enc` in `%LOCALAPPDATA%\Saba Center\data\backups`, with `--to` a
   file in that scratch folder. It asks for the recovery key (the newest one: a set written
   before a newer key was made opens with that one, D245), and prints `opened with
   key-<stamp>.json; no database was used` and `restored …`. Opened again, the app starts as
   before: started with no command, the program serves.

## Build an installer from GitHub

> **While the server is closed (2026-12-22 →)** no release can be published: the deploy run a
> tag waits for has no server to reach, and installed copies have no website to ask for what is
> new (`docs/OPERATIONS.md` §13). The steps below are for when a server answers again.

**A release.** Set the new version in both files, the app's and the window's (currently `0.2.4` on `dev` and on `main`, not yet tagged; `v0.2.3` is the last release), and merge that
into main:

```powershell
cd desktop; npm version 0.2.4 --no-git-tag-version; cd ..   # package.json and its lock
# and in app/server/__init__.py:  __version__ = "0.2.4"
```

Then push a tag of that version on that merge (`v0.2.4`), once its deploy run has passed the
release gate: the merge changes `app/server/__init__.py`, so **Actions → deploy** runs the
checks (`ci.yml`) on it before anything reaches the server, and the tag is pushed when that run
is green. The tag runs the Windows build, and the build publishes its installer as a GitHub
Release (which `sabamobela.com` auto-publishes for stable builds and pushes to installed copies
via **D247** self-update). Before anything is built it stops when the tag is not the version both files say, or
when its commit is not on main (**D242**): `v0.2.0` was tagged on a commit main took eighty
minutes later, with the review's fixes it did not have, and was published all the same. The
checks are the build script's (`--check-only --tag v0.2.4`), and a test runs them against a
repository of its own. A tag they refuse is deleted on the PC it was pushed from and on GitHub (`git tag -d v0.2.4`,
then `git push --delete origin v0.2.4`), as the message says: running the build again builds
the same commit, and the tag's name cannot be pushed again while it is there. Then the two files
are set, or the commit merged, and the merge is tagged once its deploy run has passed the
release gate. Then it builds as a PC does, in the same order: the interface,
PyInstaller, the start of the bundle (`--prove-only`), the window's tests, electron-builder, and
the start of the packed app (`--prove-window`), before anything is uploaded.
Before PyInstaller it also runs the data folder's lock's tests
(`tests/test_a_stale_lock_never_blocks_a_start.py`), as the lock is Windows' own there and
nothing else runs that part on Windows, and the window service's lookup of the program that
made a window (`tests/test_a_window_s_program_on_windows.py`, skipped anywhere else), which
the suite on Linux stands in for. A run that fails publishes nothing.

On main is not enough on its own: PR #130's merge was on main and failed its gate. So the
publish job reads how deploy.yml's run on the tagged commit ended before it takes anything the
build uploaded, which takes seconds; the gate itself is not run again. A gate that has not
passed on that commit, still running, failed or never run (a merge that changed only the window
or the documents runs none), publishes nothing and says which. Once it has passed, **Re-run
failed jobs** on the tag's run publishes what the build uploaded; a failed gate needs a fix,
merged, and a tag on that merge.

The build can only read the repository, and its checkout keeps no token: it runs npm's and
pip's install code, electron's postinstall among it. Publishing is a job of its own, the only
one that may write; it runs none of that code and takes only the two files the build uploaded.
That limits what a dependency gone bad could keep in the repository, not what it could do to
the build it runs in: only a signature vouches for an installer (H-60).

The release carries the build manifest beside the installer (D212), and its notes begin with
what Windows says of an unsigned installer. A plain `v1.2.3` is channel `stable`; a pre-release
tag (`v1.2.3-beta.1`, `v1.2.3-rc1`) is channel `beta` and is published as a GitHub pre-release,
so GitHub's *latest* never names it. Its version is set in both files as any other is.

**An installer without a release.** Open **Actions → Windows desktop installer → Run workflow**
and choose the branch. The run builds the version `desktop/package.json` says, which must be the
app's as well, and keeps the installer as the run's artifact, `Saba-Center-Setup-<version>`, for
30 days. It publishes nothing.

## Self-updating from `0.2.3+` (**D247**)

From **`0.2.3`** on, installed Windows copies update themselves without manual download:
- Every 6 hours the `check_for_update` job (or manual check via **App settings → Updates** /
  `GET /api/v1/system/update`) checks the website's offered stable Windows release after a 1-hour
  grace period and verifies its SHA-256 digest before staging the installer locally.
- **App settings → Updates** offers **Restart to update** (`POST /api/v1/system/update/install`,
  refused with `409` while a live selling run is active), or installs silently (`/S --updated
  [--force-run]`) on quit after `desktop/update.cjs` independently re-verifies the SHA-256 hash.
- On `sabamobela.com`, publishing a new stable `saba_center_desktop` version (auto-published by
  its build watcher) automatically withdraws superseded stable versions.

## Releases & manual workflow runs

`windows-desktop.yml` has built and published **`v0.2.2`** (`007ac8b`) and **`v0.2.3`** (`d2457384`)
on GitHub Releases. You can also run **Actions → Windows desktop installer → Run workflow** on any
branch to build and verify a version (artifact `Saba-Center-Setup-<version>`, 30 days) before tagging
a release (`v0.2.4` for post-0.2.3 desktop fixes). Note: open polish items from the installer review
are tracked in `todo.md §27`.
