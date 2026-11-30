#!/usr/bin/env bash
# The whole check of Saba Center, run on the server in throwaway containers: what CI runs
# (.github/workflows/ci.yml), for a release when GitHub Actions cannot run it. deploy/release.sh
# sends this script on stdin; it can also be run on the server by hand.
#
#   bash ci-on-server.sh <folder holding the commit's files>
#
# Nothing here touches the running app (saba-center-app-1) or its data volume: the containers
# have no network but the one `npm ci` and `pip` need, and an internal one between the hub's
# database shard and its throwaway PostgreSQL; all of them are removed when they finish.
#
# Python 3.12 (the server image's), in six shards side by side, and a seventh for the hub's
# PostgreSQL suites; lint and format; the web's unit tests, type check, style gate and build.
# CI also runs the suite on 3.14, the office PCs' Python -- that stays CI's.
#
# A test that fails while six shards share the machine is run once more, on its own, and named:
# timing tests have failed under that load and passed alone (todo.md, 2026-11-18). A test that
# fails twice fails the check.
set -uo pipefail
SRC="${1:?usage: ci-on-server.sh <folder holding the files of the commit>}"
OUT="$SRC.out"
SHARDS=6
PY_IMAGE=python:3.12-slim
NODE_IMAGE=node:22-slim
rm -rf "$OUT" && mkdir -p "$OUT"
if [ ! -f "$SRC/requirements.txt" ] || [ ! -d "$SRC/tests" ]; then
  echo "no Saba Center source in $SRC"
  exit 2
fi

# Python: one container installs the requirements once into a volume of its own, then the shards
# read it.
VENV="center-ci-venv"
docker volume create "$VENV" >/dev/null
docker run --rm --user root -v "$VENV":/venv -v "$SRC":/src:ro "$PY_IMAGE" sh -c '
    python -m venv /venv >/dev/null \
      && /venv/bin/pip install -q --disable-pip-version-check -r /src/requirements-server.txt \
      && /venv/bin/python -c "import fastapi, pytest; print(\"venv ok\", fastapi.__version__)"' \
  > "$OUT/venv.log" 2>&1 || { echo "the requirements did not install:"; tail -20 "$OUT/venv.log"; exit 1; }
tail -1 "$OUT/venv.log"

# The hub's PostgreSQL suites (todo.md §33, 2026-11-30). The files that import tests.hub_database
# prove row-level security against a real PostgreSQL. Here they had none and skipped, while
# .github/workflows/ci.yml ran them -- so a release this script gated shipped hub changes their
# database tests never saw. They run now in a shard of their own, one after another (they rebuild
# one database and one role: conftest.pytest_xdist_make_scheduler), against a throwaway PostgreSQL
# -- the hub's own image -- on an internal network that reaches nothing outside, removed at exit.
HUB_IMAGE="$(docker inspect -f '{{.Config.Image}}' saba-center-hub-postgres-1 2>/dev/null || echo postgres:18)"
NET="center-ci-$$"
HUB_DB="center-ci-hubdb-$$"
docker network create --internal "$NET" >/dev/null
trap 'docker rm -f "$HUB_DB" >/dev/null 2>&1 || true; docker network rm "$NET" >/dev/null 2>&1 || true' EXIT
docker run -d --name "$HUB_DB" --network "$NET" --cpus=1 \
  -e POSTGRES_USER=saba -e POSTGRES_DB=saba_hub_test -e POSTGRES_HOST_AUTH_METHOD=trust \
  --tmpfs /var/lib/postgresql:rw,size=1g "$HUB_IMAGE" >/dev/null
for _ in $(seq 1 60); do
  docker exec "$HUB_DB" pg_isready -h 127.0.0.1 -U saba -d saba_hub_test >/dev/null 2>&1 && break
  sleep 1
done
HUB_URL="postgresql+pg8000://saba@$HUB_DB:5432/saba_hub_test"

# The hub's database files to shard "db"; every other file, round-robin, to the six.
: > "$OUT/shard_db"
find "$SRC/tests" -maxdepth 1 -name 'test_*.py' -printf '%f\n' | sort | while read -r name; do
  if grep -q "from tests.hub_database import" "$SRC/tests/$name"; then
    echo "$name" >> "$OUT/shard_db"
  else
    echo "$name"
  fi
done | awk -v n="$SHARDS" -v out="$OUT" '{ print > (out "/shard" (NR % n)) }'
docker run --rm --user root --network "$NET" -v "$VENV":/venv:ro -v "$SRC":/src:ro \
  -v "$OUT":/out -v "$OUT/shard_db":/shard:ro --tmpfs /work:exec,size=1g -e HOME=/work -w /work \
  -e SABA_HUB_TEST_DATABASE_URL="$HUB_URL" \
  "$PY_IMAGE" sh -c "cp -r /src /work/s && cd /work/s \
    && /venv/bin/python -m pytest -p no:cacheprovider -q -rs \$(sed 's#^#tests/#' /shard | tr '\n' ' ') \
       > /out/pydb.txt 2>&1; echo \"SHARD_EXIT=\$?\" >> /out/pydb.txt" &
for i in $(seq 0 $((SHARDS - 1))); do
  # The shard's list is mounted, not piped: `docker run` without `-i` gives the container no stdin.
  docker run --rm --user root --network none -v "$VENV":/venv:ro -v "$SRC":/src:ro \
    -v "$OUT":/out -v "$OUT/shard$i":/shard:ro --tmpfs /work:exec,size=1g -e HOME=/work -w /work \
    "$PY_IMAGE" sh -c "cp -r /src /work/s && cd /work/s \
      && /venv/bin/python -m pytest -p no:cacheprovider -q \$(sed 's#^#tests/#' /shard | tr '\n' ' ') \
         > /out/py$i.txt 2>&1; echo \"SHARD_EXIT=\$?\" >> /out/py$i.txt" &
done

docker run --rm --user root --network none -v "$VENV":/venv:ro -v "$SRC":/src:ro "$PY_IMAGE" \
  sh -c 'cd /src && /venv/bin/python -m ruff check --no-cache app/ tests/ && /venv/bin/python -m ruff format --no-cache --check app/ tests/' \
  > "$OUT/lint.log" 2>&1 &
lint_pid=$!

# Web: the whole app folder is copied, not app/web alone: a web test reads a server file beside it.
docker run --rm --user root -v "$SRC/app":/src:ro --tmpfs /work:exec,size=3g -w /work "$NODE_IMAGE" sh -c '
    cp -r /src /work/app && cd /work/app/web || exit 91
    npm ci --no-audit --no-fund > /work/ci.txt 2>&1 || { tail -20 /work/ci.txt; echo "web npm-ci exit=1"; exit 1; }
    failed=0
    for step in test typecheck gate build; do
      npm run -s "$step" > /work/step.txt 2>&1; code=$?
      echo "web $step exit=$code"
      [ "$code" -ne 0 ] && { tail -20 /work/step.txt; failed=1; }
    done
    exit $failed' \
  > "$OUT/web.log" 2>&1 &
web_pid=$!

# The clients' app (client-desktop, H-23): its tests need Node alone -- no install, no network --
# and the seal vectors the hub's tests share (tests/fixtures/client_app).
docker run --rm --user root --network none -v "$SRC":/src:ro --tmpfs /work:exec,size=512m -w /work "$NODE_IMAGE" sh -c '
    mkdir -p /work/s/tests/fixtures && cp -r /src/client-desktop /work/s/       && cp -r /src/tests/fixtures/client_app /work/s/tests/fixtures/ && cd /work/s/client-desktop || exit 91
    node --test "test/**/*.test.cjs" > /work/out.txt 2>&1; code=$?
    echo "desktop test exit=$code $(grep -E "^# (pass|fail) " /work/out.txt | tr "
" " ")"
    [ "$code" -ne 0 ] && tail -40 /work/out.txt
    exit $code'   > "$OUT/desktop.log" 2>&1 &
desktop_pid=$!

lint_ok=0; wait "$lint_pid" && lint_ok=1
web_ok=0; wait "$web_pid" && web_ok=1
desktop_ok=0; wait "$desktop_pid" && desktop_ok=1
wait

echo "=== lint and format: $([ $lint_ok = 1 ] && echo passed || echo FAILED)"
tail -2 "$OUT/lint.log"
echo "=== web: $([ $web_ok = 1 ] && echo passed || echo FAILED)"
grep -E "exit=" "$OUT/web.log"
[ $web_ok = 1 ] || tail -25 "$OUT/web.log"
echo "=== the clients' app: $([ $desktop_ok = 1 ] && echo passed || echo FAILED)"
grep -E "exit=" "$OUT/desktop.log"
[ $desktop_ok = 1 ] || tail -40 "$OUT/desktop.log"

echo "=== python, $SHARDS shards"
shards_ok=1
for i in $(seq 0 $((SHARDS - 1))); do
  code="$(grep -ao 'SHARD_EXIT=[0-9]*' "$OUT/py$i.txt" | tail -1 | cut -d= -f2)"
  echo "shard $i ($(wc -l < "$OUT/shard$i") files): exit=${code:-none}  $(grep -aE '[0-9]+ (passed|failed)' "$OUT/py$i.txt" | tail -1)"
  [ "${code:-1}" = 0 ] || shards_ok=0
done
code="$(grep -ao 'SHARD_EXIT=[0-9]*' "$OUT/pydb.txt" | tail -1 | cut -d= -f2)"
echo "shard db ($(wc -l < "$OUT/shard_db") files, the hub's PostgreSQL): exit=${code:-none}  $(grep -aE '[0-9]+ (passed|failed)' "$OUT/pydb.txt" | tail -1)"
[ "${code:-1}" = 0 ] || shards_ok=0
# A database that was never reached makes those tests skip, which pytest counts as passing.
if grep -aq "SABA_HUB_TEST_DATABASE_URL is not set" "$OUT/pydb.txt"; then
  echo "the hub's database tests skipped: their PostgreSQL was not reached"
  shards_ok=0
fi

python_ok=$shards_ok
if [ "$shards_ok" = 0 ]; then
  grep -haE '^(FAILED|ERROR) ' "$OUT"/py*.txt | sed -E 's/^(FAILED|ERROR) ([^ ]+).*/\2/' | sort -u > "$OUT/again.txt"
  if [ ! -s "$OUT/again.txt" ]; then
    echo "a shard failed without naming a test:"; tail -30 "$OUT"/py*.txt
  else
    echo "=== run once more, on their own: $(wc -l < "$OUT/again.txt") test(s)"
    sed 's/^/  /' "$OUT/again.txt"
    # On the database's network and with its address: a hub database test run again without
    # them would skip, and a skip would read as passing on its own.
    if docker run --rm --user root --network "$NET" -v "$VENV":/venv:ro -v "$SRC":/src:ro \
        -e SABA_HUB_TEST_DATABASE_URL="$HUB_URL" \
        -v "$OUT/again.txt":/again.txt:ro --tmpfs /work:exec,size=1g -e HOME=/work -w /work "$PY_IMAGE" \
        sh -c 'cp -r /src /work/s && cd /work/s && xargs -a /again.txt -d "\n" /venv/bin/python -m pytest -p no:cacheprovider -q' \
        > "$OUT/again.log" 2>&1; then
      python_ok=1
      echo "passed on their own: failed only under the shards' load (name them in todo.md if it recurs)"
    else
      echo "FAILED again, on their own:"; grep -aE '^(FAILED|ERROR) ' "$OUT/again.log" | head -20; tail -3 "$OUT/again.log"
    fi
  fi
fi

if [ $lint_ok = 1 ] && [ $web_ok = 1 ] && [ $desktop_ok = 1 ] && [ "$python_ok" = 1 ]; then
  echo "CENTER_CI_RESULT=PASS"
  exit 0
fi
echo "CENTER_CI_RESULT=FAIL"
exit 1
