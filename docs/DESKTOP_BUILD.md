# Windows desktop installer

The desktop installer is built from the repository: on a Windows PC by one command
(`python scripts/build_installer.py`), or by GitHub Actions. A user who downloads the installer
does not need a source checkout, Python, or Node.js.

## What the installer contains

- An Electron window that hosts the existing React interface.
- The FastAPI backend, Python runtime, database migrations, and built interface, bundled as a
  local Windows backend executable.
- An NSIS installer that creates Start-menu and optional desktop shortcuts.

The backend listens only on `127.0.0.1` on an available local port. It is started with the
desktop window and stopped when the app exits. It does not run as a public website or accept
remote network connections.

## User data location

The app stores its database, Telegram account files, vault, backups, and logs under:

```text
%LOCALAPPDATA%\TG Sell Automations\data\
```

The folder keeps its old name on purpose: the product is Saba Center since 2026-11-13, and an
installed copy must find the data it already has (**D116**). The installer is now
`Saba-Center-Setup-<version>.exe`, and the app opens on a small *Saba Center · Starting* window
while its server comes up (**D121**).

This is deliberately separate from the installed program and is not removed by the
uninstaller. Settings are changed in the app (App settings → Site Settings; the proxy account on
Connects → Proxy) and kept in that folder's database. There is no `.env`, here or in the
project folder (**D101**): the wrapper hands the app its data folder and port through the
process environment, and nothing reads a file.

Back up that data directory securely. It can contain sensitive account and credential data;
do not put it in a shared folder or cloud-synced location.

## Restore a backup with the installed app

The app writes an encrypted backup set every hour into `data\backups`: three files with one
stamp, which open with the recovery key or an owner's password. On a new PC, or after the data
folder was lost, the installed app restores one with the program it already carries: the
backend, `tgsell-backend.exe`, runs a command when it is given one, as `tgsell` does in a source
install, and serves when the window starts it with none (the vault review's A5, 2026-11-25).
With the app closed, in PowerShell:

```powershell
$env:TGSELL_DATA_DIR = "$env:LOCALAPPDATA\TG Sell Automations\data"
& "$env:LOCALAPPDATA\Programs\Saba Center\resources\backend\tgsell-backend.exe" backup --restore "D:\from-backup\app-<stamp>.db.enc" --to "$env:TGSELL_DATA_DIR\app.db"
```

That is one of the steps, not all of them: a new PC must not be signed in on first, the vault
archive is restored and unpacked too, and the first sign-in after is an owner's. The whole
procedure, and what each refusal means, is `docs/OPERATIONS.md` §5, *Restore on a replacement
PC*.

**Closing the window is a stop that was asked for.** The wrapper ends the local service
outright when the app quits, and just before it does it writes `worker.stop-asked` into that
folder. The next start reads the file, removes it, and gives whatever was running — an
import, a clear — its attempt back, so closing the app during a long job does not count
against it (**D105**). If the service had already died by itself the file is not written:
that is a crash, and it counts.

## Build an installer on a Windows PC

```powershell
python scripts/build_installer.py
```

It writes `release/Saba-Center-Setup-<version>.exe` and prints the file's size and SHA-256.
Since 2026-11-24 it also writes `release/Saba-Center-Setup-<version>.exe.manifest.json` (`scripts/release_manifest.py`, D212): app, version, platform, channel, size, SHA-256 and commit, the file the website's *Desktop apps* page imports a build from.
Since 2026-11-19 this is the way that does not depend on anybody's GitHub account: the steps
are the workflow's, in the same order, and a test holds the two lists together
(`tests/test_the_installer_is_built_the_same_way_twice.py`).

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
3. **Starts that folder and asks it whether it is healthy**, as the desktop window does, in a
   data folder of its own that is thrown away afterwards. A bundle that cannot start stops the
   build here; the PC's own installation in `%LOCALAPPDATA%` is not opened by this.
4. Wraps it with Electron and NSIS.

Two switches: `--version 0.2.0` names the installer's version for this build without rewriting
`desktop/package.json`, and `--keep-modules` leaves a `node_modules` folder that is already
there alone, which saves the minutes `npm ci` takes on a PC that built yesterday.

**The installer is not signed.** Windows SmartScreen will say it does not recognise the
publisher, and a person has to choose *More info → Run anyway*. That stays so until a
code-signing certificate is bought and named in `desktop/package.json`.

**The icon** is `desktop/build/icon.ico`: the four squares of the mark on a light tile, drawn
at every size Windows asks for by `scripts/make_desktop_icon.py`. Run that script again only
when the mark changes; the test above fails if the file and the script disagree.

## Check a new installer by hand

The tests run the interface in a browser and the server in Python. What only the installed
window can show is checked by hand, on a Windows PC whose `%LOCALAPPDATA%\TG Sell Automations`
folder has been moved aside, so the first run is a first run:

1. Install, open, and sign in. *Save your recovery key* shows a key.
2. **Copy** it, and paste it somewhere: it is the key on the screen.
3. **Download** it. A Save dialog opens, the file is `saba-center-recovery-key.txt` and says
   what it is and to keep it offline, and the line under the key says to move it off the PC.
4. **Print** it. The print window opens, and the printout is the key and its four lines, with
   nothing of the app. If no print window opens, the line under the key says so (D239).
5. Close the window before *Continue*, and choose *Exit*. Open the app again and sign in:
   *Recovery key not saved* comes before the PIN. *Make a new recovery key*, with the password,
   shows a new key on the same screen; *I saved that one somewhere safe* goes on without one.
6. **Restore with the installed program.** Let an hour's backup be written, or press *Back up
   now* on Settings, then close the app. In PowerShell, with `TGSELL_DATA_DIR` set to an empty
   scratch folder (never the live one), run `tgsell-backend.exe backup --restore` on the newest
   `app-<stamp>.db.enc` in `%LOCALAPPDATA%\TG Sell Automations\data\backups`, with `--to` a
   file in that scratch folder. It asks for the recovery key (the newest one: a set written
   before a newer key was made opens with that one, D240), and prints `opened with
   key-<stamp>.json; no database was used` and `restored …`. Opened again, the app starts as
   before: started with no command, the program serves.

## Build an installer from GitHub

1. Push the desktop packaging changes to GitHub.
2. Open **Actions → Windows desktop installer → Run workflow** and select the branch to build.
3. When the run succeeds, open its **Artifacts** section and download
   `Saba-Center-Setup-0.1.0`. The artifact is retained for 30 days.
4. Run `Saba-Center-Setup-0.1.0.exe` on Windows.

To publish a durable download, create and push a semantic version tag after the packaging
changes are on the desired release branch:

```text
v0.1.0
```

Pushing a `v*` tag runs the same Windows build and attaches the installer to a GitHub Release.
The tag supplies the installer version; the workflow-dispatch build uses the desktop package
version in `desktop/package.json`.

The release carries the build manifest beside the installer (D212). A plain `v1.2.3` is channel `stable`; a pre-release tag (`v1.2.3-beta.1`, `v1.2.3-rc1`) is channel `beta` and is published as a GitHub pre-release, so GitHub's *latest* never names it.
