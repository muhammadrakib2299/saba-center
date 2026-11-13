# Windows desktop installer

The desktop installer is built from the repository by GitHub Actions. A user who downloads
the installer does not need a source checkout, Python, or Node.js.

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

**Closing the window is a stop that was asked for.** The wrapper ends the local service
outright when the app quits, and just before it does it writes `worker.stop-asked` into that
folder. The next start reads the file, removes it, and gives whatever was running — an
import, a clear — its attempt back, so closing the app during a long job does not count
against it (**D105**). If the service had already died by itself the file is not written:
that is a crash, and it counts.

## Build an installer from GitHub

1. Push the desktop packaging changes to GitHub.
2. Open **Actions → Windows desktop installer → Run workflow** and select the branch to build.
3. When the run succeeds, open its **Artifacts** section and download
   `TG-Sell-Setup-0.1.0`. The artifact is retained for 30 days.
4. Run `TG-Sell-Setup-0.1.0.exe` on Windows.

To publish a durable download, create and push a semantic version tag after the packaging
changes are on the desired release branch:

```text
v0.1.0
```

Pushing a `v*` tag runs the same Windows build and attaches the installer to a GitHub Release.
The tag supplies the installer version; the workflow-dispatch build uses the desktop package
version in `desktop/package.json`.

## Build locally (optional)

On Windows with Python 3.12 and Node.js 22 installed:

```powershell
npm ci --prefix app/web
npm run build --prefix app/web
python -m pip install -r requirements-build.txt
python -m PyInstaller --noconfirm --clean --onedir --name tgsell-backend --console `
  --add-data "alembic.ini;." `
  --add-data "app/server/migrations;app/server/migrations" `
  --add-data "app/web/dist;app/web/dist" `
  --collect-submodules app.server `
  --collect-all alembic `
  --collect-all cryptography `
  --collect-all argon2 `
  --collect-all telethon `
  --collect-all cryptg `
  desktop_backend.py
New-Item -ItemType Directory -Force desktop/resources/backend
Copy-Item dist/tgsell-backend/* desktop/resources/backend -Recurse -Force
npm ci --prefix desktop
npm run package --prefix desktop
```

The installer is written to `release/TG-Sell-Setup-0.1.0.exe`.
