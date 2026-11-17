#!/usr/bin/env bash
# Build and start Saba Center on the server, then prove it is answering (D125).
# Runs ON the server, from anywhere. Idempotent: running it again is how an update happens.
#
#   bash deploy.sh <commit-sha>
#
# The source is already in /opt/saba-center (sent by `git archive`, so there is no .git
# there). Everything the server must say for itself is in deploy/.env, which this script
# creates once and never prints.
set -euo pipefail

COMMIT="${1:-}"
KIT="${SABA_CENTER_KIT:-/opt/saba-center/deploy}"
DOMAIN_DEFAULT="${SABA_DOMAIN:-sabamobela.com}"

log() { printf '\n=== %s\n' "$*"; }

cd "$KIT"

if [ ! -f .env ]; then
  log "First run: writing deploy/.env"
  # The pepper protects every copy of the vault's key on this server. It is made here, once,
  # and kept here. If it is lost, the recovery key still opens the vault; if it leaks, change
  # nothing else and make new copies by signing in. It is never printed and never in git.
  umask 077
  {
    printf 'DOMAIN=%s\n' "$DOMAIN_DEFAULT"
    printf 'CENTER_PEPPER=%s\n' "$(head -c 48 /dev/urandom | base64 | tr -d '\n=' | tr '+/' '-_')"
  } > .env
fi
chmod 600 .env

if ! grep -q '^CENTER_PEPPER=..' .env; then
  echo "refused: deploy/.env has no CENTER_PEPPER -- it must not be made twice by accident" >&2
  exit 1
fi

if [ -n "$COMMIT" ]; then
  log "Recording BUILD_COMMIT=$COMMIT"
  if grep -q '^BUILD_COMMIT=' .env; then
    python3 - "$COMMIT" <<'PY'
import pathlib, sys
commit = sys.argv[1]
path = pathlib.Path(".env")
lines = path.read_text(encoding="utf-8").splitlines()
path.write_text(
    "\n".join(f"BUILD_COMMIT={commit}" if ln.startswith("BUILD_COMMIT=") else ln for ln in lines) + "\n",
    encoding="utf-8",
)
PY
  else
    printf 'BUILD_COMMIT=%s\n' "$COMMIT" >> .env
  fi
fi

if ! docker network inspect saba_edge >/dev/null 2>&1; then
  echo "refused: the website's network (saba_edge) is not there -- deploy the website first" >&2
  exit 1
fi

log "Building and starting"
docker compose up -d --build --remove-orphans

log "Waiting for the app to say it is healthy"
healthy=0
for attempt in $(seq 1 60); do
  state="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' saba-center-app-1 2>/dev/null || echo missing)"
  if [ "$state" = "healthy" ]; then
    healthy=1
    echo "healthy after ${attempt} attempt(s)"
    break
  fi
  sleep 5
done
if [ "$healthy" -ne 1 ]; then
  echo "::error::the app never became healthy" >&2
  docker compose logs --tail=80 app || true
  exit 1
fi

log "Containers"
docker compose ps

log "A neighbour on the proxy's network that is not the proxy (must be refused: 403)"
# The same image, asking from beside the app rather than through Caddy. If this ever prints
# 200, something other than the proxy can reach the app under its public name.
# `-i`, or the script on stdin never reaches python and this prints nothing at all -- which
# is what the first deploy did, and nothing printed reads as nothing wrong.
docker run --rm -i --network saba_edge --entrypoint python saba-center:latest - \
  "center.$(grep '^DOMAIN=' .env | cut -d= -f2-)" <<'PY' || true
import sys, urllib.error, urllib.request
request = urllib.request.Request("http://saba-center:8765/api/v1/health", headers={"Host": sys.argv[1]})
try:
    print("answered", urllib.request.urlopen(request, timeout=10).status, "-- NOT refused")
except urllib.error.HTTPError as refusal:
    print("refused with", refusal.code)
PY

log "Saba Center is up"
