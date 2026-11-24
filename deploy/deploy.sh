#!/usr/bin/env bash
set -euo pipefail

COMMIT="${1:-}"
KIT="${SABA_CENTER_KIT:-/opt/saba-center/deploy}"
DOMAIN_DEFAULT="${SABA_DOMAIN:-sabamobela.com}"

log() { printf '\n=== %s\n' "$*"; }

cd "$KIT"

if [ ! -f .env ]; then
  log "First run: writing deploy/.env"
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

for key in HUB_DB_OWNER_PASSWORD HUB_DB_APP_PASSWORD; do
  if ! grep -q "^${key}=.." .env; then
    log "Making ${key}"
    printf '%s=%s\n' "$key" "$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')" >> .env
  fi
done

if ! grep -q '^HUB_DASHBOARD_PRIVATE_KEY=..' .env || ! grep -q '^HUB_DASHBOARD_PUBLIC_KEY=..' .env; then
  log "Making the app's key for the hub's staff API"
  if ! command -v openssl >/dev/null 2>&1; then
    echo "refused: openssl is needed to make the app's key for the hub" >&2
    exit 1
  fi
  keydir="$(mktemp -d)"
  trap 'rm -rf "$keydir"' EXIT
  (umask 077 && openssl genpkey -algorithm ed25519 -out "$keydir/key.pem")
  openssl pkey -in "$keydir/key.pem" -pubout -out "$keydir/pub.pem"
  sed -i '/^HUB_DASHBOARD_PRIVATE_KEY=/d;/^HUB_DASHBOARD_PUBLIC_KEY=/d' .env
  printf 'HUB_DASHBOARD_PRIVATE_KEY=%s\n' "$(base64 -w0 < "$keydir/key.pem")" >> .env
  printf 'HUB_DASHBOARD_PUBLIC_KEY=%s\n' "$(base64 -w0 < "$keydir/pub.pem")" >> .env
  rm -rf "$keydir"
  trap - EXIT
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

log "Building the hub's image"
docker build --quiet -f hub.Dockerfile -t saba-hub:latest .. >/dev/null

for pair in \
  "HUB_INTAKE_PRIVATE_KEY HUB_INTAKE_PUBLIC_KEY" \
  "HUB_SIGNING_KEY HUB_SIGNING_PUBLIC_KEY"
do
  set -- $pair
  if ! grep -q "^$1=.." .env && grep -q "^$2=.." .env; then
    sed -i "/^$1=/d;/^$2=/d" .env
  elif grep -q "^$1=.." .env && ! grep -q "^$2=.." .env; then
    sed -i "/^$1=/d;/^$2=/d" .env
  fi
done

missing="$(for key in HUB_INTAKE_PRIVATE_KEY HUB_INTAKE_PUBLIC_KEY HUB_SIGNING_KEY HUB_SIGNING_PUBLIC_KEY HUB_MASTER_KEY HUB_BLIND_KEY; do grep -q "^${key}=.." .env || echo "$key"; done)"
if [ -n "$missing" ]; then
  log "Making the hub's keys: $(echo "$missing" | tr '\n' ' ')"
  # `if`, not `grep && echo`: when the last key is missing that would end the loop on a failure,
  # and `set -e` would stop the deploy here with nothing printed (the 2026-11-24 10:56 deploy).
  have="$(for key in HUB_INTAKE_PRIVATE_KEY HUB_INTAKE_PUBLIC_KEY HUB_SIGNING_KEY HUB_SIGNING_PUBLIC_KEY HUB_MASTER_KEY HUB_BLIND_KEY; do if grep -q "^${key}=.." .env; then echo "$key"; fi; done)"
  made="$(mktemp)"
  trap 'rm -f "$made"' EXIT
  if ! printf '%s\n' "$have" | docker run --rm -i --network none --entrypoint python saba-hub:latest -m app.hub.make_keys > "$made"; then
    echo "refused: the hub image could not generate the missing keys" >&2
    rm -f "$made"
    trap - EXIT
    exit 1
  fi
  for key in $missing; do
    if ! grep -q "^${key}=.." "$made"; then
      echo "refused: key generation did not produce $key" >&2
      rm -f "$made"
      trap - EXIT
      exit 1
    fi
  done
  cat "$made" >> .env
  rm -f "$made"
  trap - EXIT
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

log "Waiting for the hub to say it is healthy"
healthy=0
for attempt in $(seq 1 60); do
  state="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' saba-center-hub-1 2>/dev/null || echo missing)"
  if [ "$state" = "healthy" ]; then
    healthy=1
    echo "healthy after ${attempt} attempt(s)"
    break
  fi
  sleep 5
done
if [ "$healthy" -ne 1 ]; then
  echo "::error::the hub never became healthy" >&2
  docker compose logs --tail=80 hub-migrate hub || true
  exit 1
fi

log "Waiting for the hub's staff process to say it is healthy"
healthy=0
for attempt in $(seq 1 60); do
  state="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' saba-center-hub-staff-1 2>/dev/null || echo missing)"
  if [ "$state" = "healthy" ]; then
    healthy=1
    echo "healthy after ${attempt} attempt(s)"
    break
  fi
  sleep 5
done
if [ "$healthy" -ne 1 ]; then
  echo "::error::the hub's staff process never became healthy" >&2
  docker compose logs --tail=80 hub-staff || true
  exit 1
fi

log "Containers"
docker compose ps

log "The worker holds its keys and reaches nothing but the hub's database (H-21, D223)"
[ "$(docker inspect -f '{{.State.Running}}' saba-center-hub-worker-1)" = "true" ]
docker compose exec -T hub-worker python -c "from app.hub.config import get_hub_settings; from app.hub.worker import WorkerKeys; WorkerKeys.from_settings(get_hub_settings()); print('the worker holds its keys')"
if docker compose exec -T hub-worker python -c "import urllib.request; urllib.request.urlopen('https://${DOMAIN_DEFAULT}', timeout=5)" >/dev/null 2>&1; then
  echo "::error::the worker reached the internet -- it must not" >&2
  exit 1
fi
echo "the worker reaches no address outside its network, as it should not"

log "The app reads the hub's staff API with its own key (H-16, D220)"
docker compose exec -T app python - <<'PY'
from app.server.infra import hub_staff
seen = hub_staff.read("overview", person="deploy:check")
print("the hub's staff API answered: installations", seen["installations"]["total"],
      "online", seen["installations"]["online"], "events", seen["events"]["all"])
PY

log "The proxy's network does not reach the hub's staff process (must not answer)"
docker run --rm -i --network saba_edge --entrypoint python saba-hub:latest - <<'PY'
import sys, urllib.request
try:
    urllib.request.urlopen("http://hub-staff:8771/hub/v1/health", timeout=5)
except Exception as refused:
    print("not reachable from the proxy's network, as it should be:", type(refused).__name__)
    sys.exit(0)
print("REACHED from the proxy's network -- it must not be")
sys.exit(1)
PY

log "The website's network reaches the hub (its HUB_URL, http://hub:8770)"
docker run --rm -i --network saba_edge --entrypoint python saba-hub:latest - <<'PY'
import urllib.request
print("the hub answered", urllib.request.urlopen("http://hub:8770/hub/v1/health", timeout=10).status)
PY

log "The hub reaches the website's keys (through Caddy, the real certificate)"
docker compose exec -T hub python - "https://$(grep '^DOMAIN=' .env | cut -d= -f2-)/api/v1/center/jwks" <<'PY'
import sys
import httpx
answer = httpx.get(sys.argv[1], timeout=10, follow_redirects=False)
keys = answer.json().get("keys", []) if answer.status_code == 200 else []
print("the website's key set answered", answer.status_code, "with", len(keys), "key(s)")
sys.exit(0 if answer.status_code == 200 and keys else 1)
PY

log "A neighbour on the proxy's network that is not the proxy (must be refused: 403)"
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
