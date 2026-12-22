---
name: fix-bug
description: Use when a defect, a failing test or wrong behaviour in this repository has to be fixed.
argument-hint: "<what is wrong, and how it was seen>"
---

# Fix a defect

The defect: $ARGUMENTS

Work in this order. Each step ends with something that can be shown.

1. **See it.** Reproduce the defect and write down exactly how: the command, the input, the line
   printed. For the app itself, on a scratch copy (skill `run-app`), never on the operator's
   `data/`. If it cannot be reproduced, say so and stop: a guess is not a fix.
2. **Find the cause, not the place it showed.** Read `bugs.md` and `lessons.md` for the same
   area first; many defects here have a relative that was fixed before.
3. **Write the test that fails.** Its file name is the sentence that was false
   (`tests/test_another_program_on_the_apps_port_is_not_the_app.py`). Run it and read the
   failure: it must fail because of the defect, not because of a typo or a missing import.
4. **Fix it at the cause**, with the smallest change that makes the sentence true. Keep the
   layers (`CLAUDE.md`, *Architecture*). A comment says what and why in plain words.
5. **Run the checks** (skill `check`): the new test, the tests of the area, then the gate.
6. **Write the records** (skill `records`): a `bugs.md` entry even for a one-line fix, a
   `lessons.md` section if the fix taught something, and `todo.md`.

Along the way:

- A second defect found on the way gets its own test and its own `bugs.md` entry, or is written
  down as OPEN. It is not folded silently into this fix.
- A defect that is not this project's (the PC, another program, a provider) is recorded as
  NOT OURS, with what was seen and what the project now does about it.
- Commit or push only when asked.
