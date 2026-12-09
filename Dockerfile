# Saba Center, for a server (D125). A PC does not use this file: there the app is started by
# start.bat, or installed by the Windows installer, and answers that PC alone.
#
# One image, one process, one port: the API, the worker and the built interface, as on a PC
# (ARCHITECTURE section 1). Everything the app keeps is under /var/lib/saba-center, which the
# server mounts as a volume: `data/` (the database, the vault, backups) and `deliveries/`,
# which the app puts beside its data folder.
#
# The image holds no setting that makes it a server. That is the server's own to say:
# TGSELL_PUBLIC_URL and TGSELL_TRUSTED_PROXY (docs/env.md). Without them a container answers
# 127.0.0.1 inside itself and nobody else, exactly as a PC does.

# --- the interface -----------------------------------------------------------------------
FROM node:22-bookworm-slim AS interface
WORKDIR /build/app/web
COPY app/web/package.json app/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY app/web/ ./
RUN npm run build

# --- the app -----------------------------------------------------------------------------
FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TGSELL_DATA_DIR=/var/lib/saba-center/data \
    TGSELL_HOST=0.0.0.0 \
    TGSELL_PORT=8765 \
    TGSELL_OPEN_BROWSER=false \
    TGSELL_OPEN_DESKTOP_APP=false \
    TGSELL_RUN_AS_ADMIN=false \
    TGSELL_TOOLS_AUTOSETUP=false

WORKDIR /srv/saba-center
COPY requirements.txt requirements-server.txt ./
# The server's own libraries too (D221): AI is center.sabamobela.com's alone.
RUN pip install -r requirements-server.txt

COPY alembic.ini ./
COPY app/server ./app/server
# The one part of the hub center runs: the seal a client's delivery is handed over under
# (D234, `app/server/services/hub_sending.py`). Pure -- the standard library and cryptography
# -- and, since D259, the hub's check of a program's bound token and its proof (`app/hub/auth`):
# a member's own desktop asks center for its connections, signed in as the hub checks it. Both
# need only what center has; nothing else of the hub comes with them.
COPY app/hub/__init__.py app/hub/sealing.py ./app/hub/
COPY app/hub/auth ./app/hub/auth
COPY --from=interface /build/app/web/dist ./app/web/dist

# Not root, and nothing of the app's own is writable by it: only the volume is.
RUN useradd --uid 10001 --no-create-home --home-dir /var/lib/saba-center --shell /usr/sbin/nologin saba \
    && mkdir -p /var/lib/saba-center/data /var/lib/saba-center/deliveries \
    && chown -R saba:saba /var/lib/saba-center
USER saba
VOLUME ["/var/lib/saba-center"]
EXPOSE 8765

# From inside, as this machine: the full answer, which says the worker is running too.
HEALTHCHECK --interval=15s --timeout=5s --start-period=40s --retries=5 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/api/v1/health', timeout=3)"]

# Exec form, so the app is process 1 and its own stop is what a `docker stop` reaches.
CMD ["python", "-m", "app.server.cli", "serve"]
