#!/usr/bin/env bash
# Ship one commit of Saba Center to the server and start it there (D125): the one definition of
# "deployed". The pipeline runs it (.github/workflows/deploy.yml), and so can a person at a PC --
# which is the point. On 2026-11-18 GitHub Actions stopped starting jobs on the account (billing),
# and a day of work merged to `main` waited with no road to the server but by hand.
#
#   bash deploy/release.sh                  # origin/main, after the checks have passed on the server
#   bash deploy/release.sh --ref <commit>   # a commit that is on origin/main
#   bash deploy/release.sh --no-checks      # its checks already passed (the pipeline's own CI job)
#
# Runs where git is -- a PC or the runner -- never on the server. It reaches the server through
# $SABA_SSH, a command that is given the remote command as its last argument. By default that is
# `ssh -o BatchMode=yes saba-vps`: an alias in ~/.ssh/config with the address, `User root` and the
# key (docs/OPERATIONS.md, "Deploying to center.sabamobela.com").
#
# In order, stopping at the first thing that fails -- and before step 4 nothing on the server has
# changed:
#   1. the commit: `origin/main` unless one is named, and refused unless it is on `origin/main`
#   2. the checks: the secret scan here, then the whole suite on the server in throwaway
#      containers (deploy/ci-on-server.sh). Skipped by --no-checks
#   3. a consistent copy of the server's database, taken while the app runs; the last 10 are kept
#   4. the commit's files to /opt/saba-center: unpacked beside it, counted, then made to match
#      exactly -- a file the commit no longer has goes, deploy/.env (the server's own) stays
#   5. deploy/deploy.sh <commit> on the server: build, start, wait until healthy
#   6. from here: the container runs this commit, and the public address answers
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REF=""
CHECKS=1
ANY_REF=0

usage() { sed -n '2,25p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }
while [ $# -gt 0 ]; do
  case "$1" in
    --ref) REF="${2:?--ref needs a commit}"; shift 2 ;;
    --no-checks) CHECKS=0; shift ;;
    # The pipeline's own trigger is a push to main; it has no credentials to fetch with.
    --any-ref) ANY_REF=1; shift ;;
    -h | --help) usage; exit 0 ;;
    *) echo "unknown argument: $1 (see --help)" >&2; exit 2 ;;
  esac
done

# A command and its options, split on spaces on purpose.
read -r -a SSH <<< "${SABA_SSH:-ssh -o BatchMode=yes saba-vps}"
remote() { "${SSH[@]}" "$@"; }
log() { printf '\n=== %s\n' "$*"; }
refuse() { echo "refused: $*" >&2; exit 1; }

APP=saba-center-app-1
DEST=/opt/saba-center
INCOMING=/opt/saba-center.incoming

# --- 1. the commit ------------------------------------------------------------------------
log "The commit"
if [ "$ANY_REF" -eq 0 ]; then
  git -C "$ROOT" fetch --quiet origin main
fi
REF="${REF:-origin/main}"
COMMIT="$(git -C "$ROOT" rev-parse --verify --quiet "${REF}^{commit}")" \
  || refuse "$REF is not a commit in this repository"
if [ "$ANY_REF" -eq 0 ] && ! git -C "$ROOT" merge-base --is-ancestor "$COMMIT" origin/main; then
  refuse "$COMMIT is not on origin/main: the server runs what main holds (--any-ref overrides)"
fi
echo "$COMMIT  $(git -C "$ROOT" log -1 --format=%s "$COMMIT")"

remote true || refuse "cannot reach the server with: ${SSH[*]}"
running="$(remote "docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' $APP 2>/dev/null" \
  | sed -n 's/^BUILD_COMMIT=//p' || true)"
echo "the server runs ${running:-nothing yet}"
if [ -n "$running" ] && git -C "$ROOT" cat-file -e "${running}^{commit}" 2>/dev/null; then
  echo "what changes:"
  git -C "$ROOT" log --oneline --no-decorate "${running}..${COMMIT}" -- app requirements.txt \
    Dockerfile .dockerignore alembic.ini deploy | sed 's/^/  /' | head -40
fi

# --- 2. the checks ------------------------------------------------------------------------
if [ "$CHECKS" -eq 1 ]; then
  log "The secret scan (CI's first job)"
  PY=""
  # The project's own Python first, as the commit hook finds it (.githooks/pre-commit): on a
  # PC whose only Python is this checkout's .venv, PATH has the Microsoft Store's stand-in and
  # nothing else, and the checks refused for want of a Python one folder away (todo.md §28).
  for candidate in "$ROOT/.venv/Scripts/python.exe" "$ROOT/.venv/bin/python" python3 python; do
    # `python3` on Windows can be the Microsoft Store's stand-in, which runs nothing.
    if "$candidate" -c "import sys" >/dev/null 2>&1; then PY="$candidate"; break; fi
  done
  [ -n "$PY" ] || refuse "no Python here to run scripts/scan_secrets.py (--no-checks skips the checks)"
  (cd "$ROOT" && "$PY" scripts/scan_secrets.py --rev "$COMMIT")

  log "The whole suite, on the server (throwaway containers; the running app is not touched)"
  work="/root/ci/center-${COMMIT:0:12}"
  git -C "$ROOT" archive --format=tar "$COMMIT" | gzip -9 \
    | remote "rm -rf $work && mkdir -p $work && tar -xzf - -C $work"
  # The checker is this checkout's, sent on stdin; the commit is what it checks. So an older
  # commit, from before the checker existed, can be checked the same way.
  status=0
  remote "bash -s -- $work" < "$ROOT/deploy/ci-on-server.sh" || status=$?
  remote "rm -rf $work"
  [ "$status" -eq 0 ] || refuse "the checks did not pass on $COMMIT; nothing on the server was changed"
fi

# --- 3. a copy of the database ------------------------------------------------------------
log "A copy of the server's database"
# SQLite's own backup, from a read-only connection: consistent while the app writes. Streamed out
# through `docker exec`, because `docker cp` cannot read the container's /tmp, which is a tmpfs.
remote 'bash -s' <<'SNAPSHOT'
set -euo pipefail
app=saba-center-app-1
dir=/root/saba-center-snapshots
if [ "$(docker inspect -f '{{.State.Running}}' "$app" 2>/dev/null)" != "true" ]; then
  echo "the app is not running: nothing to copy"; exit 0
fi
env="$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$app")"
data="$(printf '%s\n' "$env" | sed -n 's/^TGSELL_DATA_DIR=//p')"
from="$(printf '%s\n' "$env" | sed -n 's/^BUILD_COMMIT=//p' | cut -c1-12)"
install -d -m 700 "$dir"
file="$dir/app-$(date -u +%Y%m%dT%H%M%SZ)-${from:-unknown}.db.gz"
docker exec -i -e "DB=${data:?no TGSELL_DATA_DIR on the container}/app.db" "$app" python - <<'PY' | gzip -c > "$file"
import os, shutil, sqlite3, sys
source = sqlite3.connect(f"file:{os.environ['DB']}?mode=ro", uri=True)
copy = sqlite3.connect("/tmp/release-snapshot.db")
source.backup(copy)
copy.close()
source.close()
with open("/tmp/release-snapshot.db", "rb") as made:
    shutil.copyfileobj(made, sys.stdout.buffer)
os.remove("/tmp/release-snapshot.db")
PY
gzip -t "$file"
chmod 600 "$file"
echo "kept $file ($(du -h "$file" | cut -f1))"
ls -1t "$dir"/app-*.db.gz | tail -n +11 | xargs -r rm -f
SNAPSHOT

# --- 4. the files -------------------------------------------------------------------------
log "The commit's files to $DEST"
expected="$(git -C "$ROOT" ls-tree -r --name-only "$COMMIT" | wc -l | tr -d ' ')"
git -C "$ROOT" archive --format=tar "$COMMIT" | gzip -9 \
  | remote "rm -rf $INCOMING && mkdir -p $INCOMING && tar -xzf - -C $INCOMING"
remote "bash -s -- $expected" <<'SYNC'
set -euo pipefail
expected="$1"
got="$(find /opt/saba-center.incoming \( -type f -o -type l \) | wc -l)"
if [ "$got" != "$expected" ]; then
  echo "refused: $got files arrived and the commit has $expected; /opt/saba-center is unchanged" >&2
  exit 1
fi
mkdir -p /opt/saba-center
# --delete takes away what the commit no longer has, so the image is built from exactly the
# commit. deploy/.env is the server's own (deploy.sh makes it; it is never in git): excluded,
# which also keeps --delete off it.
rsync -a --delete --exclude=/deploy/.env --itemize-changes \
    /opt/saba-center.incoming/ /opt/saba-center/ \
  | awk '/^\*deleting/ { print "  removed " $2; n++ } END { print (n + 0) " files removed that the commit no longer has" }'
rm -rf /opt/saba-center.incoming
[ -f /opt/saba-center/deploy/.env ] || echo "no deploy/.env yet: deploy.sh makes one (a first deploy)"
SYNC
echo "$DEST holds the commit's $expected files"

# --- 5. build and start -------------------------------------------------------------------
log "Build and start"
remote "bash $DEST/deploy/deploy.sh $COMMIT"

# --- 6. seen from outside -----------------------------------------------------------------
log "Seen from outside"
running="$(remote "docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' $APP" \
  | sed -n 's/^BUILD_COMMIT=//p')"
[ "$running" = "$COMMIT" ] || refuse "the container runs ${running:-no commit}, not $COMMIT"
domain="$(remote "sed -n 's/^DOMAIN=//p' $DEST/deploy/.env")"
url="https://center.${domain:?no DOMAIN in deploy/.env}/api/v1/health"
code=000
for _ in 1 2 3 4 5 6; do
  code="$(curl -sS -o /dev/null -w '%{http_code}' -m 25 "$url" 2>/dev/null || true)"
  [ "$code" = 200 ] && break
  sleep "${SABA_RELEASE_WAIT:-5}"  # seconds between tries; the tests set 0
done
[ "$code" = 200 ] || refuse "$url answered ${code:-nothing}"
echo "$url answers 200; the container runs $COMMIT"
log "Released $COMMIT"
