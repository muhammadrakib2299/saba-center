# TODO-NOW — the live checkpoint

**Why this file exists.** The power goes out here without warning, and the PC dies with it.
This file is saved after every step, so the next session — a person, or Claude — can pick the
work up in a minute instead of guessing. `docs/TODO.md` is the long backlog and now holds **the
build sequence**; `SESSION.md` is the history. **This file is only what is happening right
now.**

Status marks: `[x]` done · `[~]` doing now · `[ ]` not started · `[!]` needs the operator

---

## Read this first if you are starting on the home laptop

**Last worked on:** the office desktop, **DESKTOP-1USL5GS**, 2026-09-07, 19:30 → 22:15 local.
**Next session:** the home laptop, about 00:15 local.

Three things about moving machines, in the order they will bite:

1. **This session's commits are on the desktop and have NOT been pushed.** §186 went to
   `origin/dev` this morning; **§187 (the worker fix) and §188 (this write-up) did not**.
   Ask the desktop what it is holding, and send it:

   ```
   git log --oneline origin/dev..dev        # what the laptop cannot see yet
   git push origin dev
   ```

   Without that push the laptop cannot see tonight's work, and the two machines diverge.
2. **The database does not travel with git.** `data/` is gitignored. Every count in
   SESSION.md's *Where this stands* block is the desktop's: 226 accounts, 899 sales, 208 dead
   exits. **The laptop's numbers will be different, and neither reading is wrong.** Re-read
   `data/app.db` there before believing any figure.
3. **`.env` does not travel either.** The desktop's kookeey identity is the pre-rotation one
   and 208 of its 222 exits answer `auth_failed`. Check the laptop's own `.env` against
   `docs/kookeey/TROUBLESHOOTING.md` §1 before concluding anything about dead stock.

---

## Right now

| | |
|---|---|
| **Doing** | nothing — stopped at the operator's word, at a clean point |
| **Next** | `docs/TODO.md` → **The build sequence** → **Phase 1**, BOT - STAR |
| **Last saved** | 2026-09-07 22:20 (+06) |
| **Branch** | `dev`, clean tree, **ahead of `origin/dev` and unpushed** — see the box above |
| **Tests** | **1,539 passed · 5 skipped · 0 failed** (1,544), run in full at 21:34 |

---

## Done this session (2026-09-07 evening)

- [x] **Recovered the interrupted work.** The power cut left `app/server/worker.py` and one
      test file modified and uncommitted. Both were finished, not discarded.
- [x] **§187 — a serial task waits its turn** (`ded67f7`). The worker's batch fill claimed
      whatever was next, so a one-minute price pass could open the operator's own session file
      beside a live run. And the per-account guard read only the twenty candidates in front of
      it, so a lease further back was invisible. Two new tests, both of which fail on the old
      code.
- [x] **SESSION.md caught up.** §186 (the security work committed this morning without an
      entry) and §187 are both written up, and the *Where this stands* block — which still
      described a different laptop — was replaced with this desktop's own reading.
- [x] **§188 — BOT - STAR, read but not changed.** The operator asked why `/cap` stopped
      working. The record says it stopped on **10 August**, not today: 91 asks, one answer, the
      first one. Its channel is fine (59 countries, read at 15:10Z). Its 144 sales read $0.00
      because the price is on an inline **button** the record does not keep. Full entry in
      SESSION.md §188; the work it implies is Phase 1 of the build sequence.
- [x] **`docs/TODO.md` rewritten at the top.** A new **build sequence** — seven phases in the
      order they should be done, each one a commit, with the verify-and-record rhythm spelled
      out — and a new section holding every open finding from the four audits.

## Not done, and why

- [ ] **Phase 1 itself.** No code was written for BOT - STAR. The operator said to write the
      plan and stop.
- [ ] **The commits are not pushed.** See the box above.
- [ ] **Telegram Web could not be read.** The Chrome profile this session can drive is signed
      out of `web.telegram.org` (it shows the QR screen), and signing in on the operator's
      behalf is not something to do unasked. The app's own 1,821-message record answered the
      question instead.
- [ ] **Chrome could not open `127.0.0.1:8765`** this evening — every navigation ended on an
      error page while `curl` got `200` from the same URL in the same second. The system proxy
      is off; not diagnosed further. Worth one look next time the app is up.

---

## When you sit down at the laptop

```
git pull                                  (after the desktop has pushed)
.venv/Scripts/python -m pytest -q         ~9 min — expect 1,539 passed, 5 skipped
.venv/Scripts/python -m ruff check app/ tests/
```

Then open `docs/TODO.md` at **The build sequence** and start **Phase 1.1**. It names the files,
the tests to write first, and the gates to run. Save this file after every step.

## If you are resuming after another power cut

1. Read the **Right now** table. A step marked `[~]` is where it stopped.
2. `git status`. Files marked `M` are the unfinished work — **do not discard them**.
3. Run the two commands above before touching anything.
4. Continue from the `[~]` step.
