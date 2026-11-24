# The hub, for the server (H-15; D182, D203). Built from the repository's root:
#
#   docker build -f deploy/hub.Dockerfile -t saba-hub .
#
# Its own image: the hub carries none of the desktop app's code (app/server), and the app's image
# none of the hub's. One process, `python -m app.hub` (uvicorn) on 8770, as an unprivileged user
# that writes nothing: everything the hub keeps is in its own PostgreSQL. The same image runs
# `python -m app.hub.provision` once before it, as the database's owner (deploy/docker-compose.yml,
# `hub-migrate`): the migrations, and the hub's role set to exactly its rights.
#
# The image holds no address and no secret: the server says them (SABA_HUB_*, docs/env.md).

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    SABA_HUB_HOST=0.0.0.0 \
    SABA_HUB_PORT=8770

WORKDIR /srv/saba-hub
COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY alembic.ini ./
COPY app/hub ./app/hub

# Not root, and nothing of its own is writable by it.
RUN useradd --uid 10002 --no-create-home --home-dir /srv/saba-hub --shell /usr/sbin/nologin hub
# Where clients' sealed files wait for the worker (H-20), and where accounts' files are kept
# (H-22): the volumes mounted here start out owned by the hub, as these folders are.
RUN mkdir -p /var/lib/saba-hub/intake /var/lib/saba-hub/files \n    && chown hub:hub /var/lib/saba-hub/intake /var/lib/saba-hub/files
USER hub
EXPOSE 8770

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8770/hub/v1/health', timeout=3)"]

# Exec form, so uvicorn is process 1 and a `docker stop` reaches it.
CMD ["python", "-m", "app.hub"]
