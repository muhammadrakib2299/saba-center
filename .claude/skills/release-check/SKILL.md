---
name: release-check
description: Use when asked whether dev can be merged to main, released, tagged or deployed, or before any merge to main, tag or deploy in this repository.
---

# Before a merge to main, a tag or a deploy

This skill reads and reports. It merges nothing, tags nothing and pushes nothing: those are the
owner's to say, one at a time.

## What each step sets off

- A merge to `main` that touches `app/**`, `requirements*.txt`, `alembic.ini`, `Dockerfile`,
  `.dockerignore`, `deploy/**` or the workflows runs CI and then `deploy/release.sh` against the
  server. A merge of documents and tests alone deploys nothing.
- A `v*` tag publishes installers.
- CI does not run for `dev` (D209): what was checked on a PC is all that was checked.
- `gh pr merge --auto` does not wait for the checks in this repository;
  `scripts/merge_when_green.py` is the gate that does.

## The check

1. **Is there a server?** Read *Where this stands* in `SESSION.md` and `docs/OPERATIONS.md` §12
   and §13. While the server is closed, a merge that changes the app starts a deploy with no
   server to reach: say so first, and recommend waiting unless the owner wants exactly that.
2. **What would go.** `git fetch origin`, then `git log --oneline origin/main..origin/dev` and
   `git diff --stat origin/main...origin/dev`. Say whether the changed paths set off a deploy.
3. **Is it pushed and clean.** `git status`; local `dev` against `origin/dev`.
4. **Is it green.** Run the gate (skill `check`) on the commit that would be merged, or name the
   run that was made on it. Failures by name.
5. **Do the records agree.** The version named in *Where this stands*, the newest decision
   number, and `todo.md`'s *Now* block all describe this commit.
6. **Migrations.** If the change adds an Alembic revision, say so: the deploy upgrades the server's
   database, and that is not undone by reverting the merge.

## The report

One line first: ready, or not ready and why. Then the six answers, each with what was run. End
with the exact next step for the owner to approve, and wait for it.

Never make the repository public (README, *Merging to `main`*).
