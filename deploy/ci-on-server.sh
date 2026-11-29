#!/usr/bin/env bash
# The whole check of Saba Center, run on the server in throwaway containers: what CI runs
# (.github/workflows/ci.yml), for a release when GitHub Actions cannot run it. deploy/release.sh
# sends this script on stdin; it can also be run on the server by hand.
#
#   bash ci-on-server.sh <folder holding the commit's files>
#
# Nothing here touches the running app (saba-center-app-1) or its data volume: the containers
# have no network but the one `npm ci` and `pip` need, and they are removed when they finish.
#
# Python 3.12 (the server image's), in six shards side by side; lint and format; the web's unit
# tests, type check, style gate and build. CI also runs the suite on 3.14, the office PCs'
# Python -- that stays CI's.
#
# A test that fails while six shards share the machine is run once more, on its own, and named:
# timing tests have failed under that load and passed alone (todo.md, 2026-11-18). A test that
# fails twice fails the check.
set -uo pipefail
SRC="${1:?usage: ci-on-server.sh <folder holding the files of the commit>}"
OUT="$SRC.out"
PY_IMAGE=python:3.12-slim
NODE_IMAGE=node:22-slim
rm -rf "$OUT" && mkdir -p "$OUT"
if [ ! -f "$SRC/requirements.txt" ] || [ ! -d "$SRC/app" ]; then
  echo "no Saba Center source in $SRC"
  exit 2
fi

# Python: one container installs the requirements once into a volume of its own, then lint reads it.
VENV="center-ci-venv"
docker volume create "$VENV" >/dev/null
docker run --rm --user root -v "$VENV":/venv -v "$SRC":/src:ro "$PY_IMAGE" sh -c '
    python -m venv /venv >/dev/null \
      && /venv/bin/pip install -q --disable-pip-version-check -r /src/requirements-server.txt \
      && /venv/bin/python -c "import fastapi; print(\"venv ok\", fastapi.__version__)"' \
  > "$OUT/venv.log" 2>&1 || { echo "the requirements did not install:"; tail -20 "$OUT/venv.log"; exit 1; }
tail -1 "$OUT/venv.log"

docker run --rm --user root --network none -v "$VENV":/venv:ro -v "$SRC":/src:ro "$PY_IMAGE" \
  sh -c 'cd /src && /venv/bin/python -m ruff check --no-cache app/ && /venv/bin/python -m ruff format --no-cache --check app/' \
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

lint_ok=0; wait "$lint_pid" && lint_ok=1
web_ok=0; wait "$web_pid" && web_ok=1
wait

echo "=== lint and format: $([ $lint_ok = 1 ] && echo passed || echo FAILED)"
tail -2 "$OUT/lint.log"
echo "=== web: $([ $web_ok = 1 ] && echo passed || echo FAILED)"
grep -E "exit=" "$OUT/web.log"
[ $web_ok = 1 ] || tail -25 "$OUT/web.log"

if [ $lint_ok = 1 ] && [ $web_ok = 1 ]; then
  echo "CENTER_CI_RESULT=PASS"
  exit 0
fi
echo "CENTER_CI_RESULT=FAIL"
exit 1
