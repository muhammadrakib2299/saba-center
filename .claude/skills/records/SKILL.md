---
name: records
description: Use when a change to this repository is finished or about to be committed, when a decision was made or a defect was found or fixed, or when asked to update the docs, the records, SESSION.md, todo.md, bugs.md, lessons.md or DECISIONS.md.
---

# Records

In this project a change is not done until its records are written. The next person, or the
next session, reads them instead of the diff.

## Which file gets what

| File | What goes in | Where |
|---|---|---|
| `docs/DECISIONS.md` | A choice that could have gone another way: what was decided, why, what would overturn it | A new `### Dnnn — title` at the end, with the next free number |
| `SESSION.md` | What this session did, checked and left open | Replace the rows of *Where this stands* at the top; append a `## YYYY-MM-DD — title` entry at the end |
| `todo.md` | What is open now, and the checklist of this task | Rewrite the *Now* block at the top; add the next numbered section |
| `bugs.md` | Every defect: how it was seen, how it was reproduced, the cause, the fix, the test that holds it | A dated entry; a defect left open is marked OPEN, one that is not this project's is marked NOT OURS |
| `lessons.md` | What a fix taught that the next change should know | The next numbered section at the end |
| `README.md` and `docs/*.md` | Whatever the change made untrue: commands, counts, settings (`docs/env.md`), endpoints (`docs/API.md`), the runbook (`docs/OPERATIONS.md`) | In place |

## How

1. Find the next number in the file itself, never from memory:
   `grep -n "^### D[0-9]* " docs/DECISIONS.md | tail -1`, and the last heading of `todo.md` and
   `lessons.md`. Then search the repository for the old range (`D1–Dnnn`, in `docs/DECISIONS.md`) and move it.
2. Open the newest entry of the file and write in its shape: the same headings, the same order,
   the same plain sentences.
3. Write what is true and checked. Numbers are the ones a tool printed in this session, with the
   command. A failing test is named in full. What was not done is said as not done.
4. Search for every sentence the change made untrue (`grep -rn` for the old command, count or
   name across `README.md`, `docs/` and the root records) and mend each.
5. Older entries are history: add to them, never rewrite them.
6. Check that every link and file name added leads somewhere.

No secret, token, password or real phone number goes into a record: say where a thing lives,
not what it is.
