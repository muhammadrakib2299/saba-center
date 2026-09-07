# TODO-NOW — the live checkpoint

**Why this file exists.** The power goes out here without warning, and the PC dies with it.
This file is saved after every step, so the next session — a person, or Claude — can pick the
work up in a minute instead of guessing. `docs/TODO.md` is the long backlog and holds **the
build sequence**; `SESSION.md` is the history. **This file is only what is happening right
now.**

Status marks: `[x]` done · `[~]` doing now · `[ ]` not started · `[!]` needs the operator

---

## There is one machine, and you are on it

An earlier checkpoint said this work sat unpushed on *the office desktop, DESKTOP-1USL5GS*.
**That was wrong.** `hostname` is **DESKTOP-IPQ2GLC** at
`D:\SB Projects\Master TG-Sell\TG_Sell_Automation`; the path that note named does not exist
here; `git reflog` shows §186–§188 were authored in this working copy; and `.venv/pyvenv.cfg`
records the venv as created at this path. Full reasoning in `SESSION.md` §189.

---

## Right now

| | |
|---|---|
| **Doing** | `[~]` **Phases 1–3 complete**, full gate running before their commit |
| **Next** | **Phase 4 + 6** (backend, tests already written), then the frontend batch, then Phase 7 |
| **Last saved** | 2026-09-08 03:00 (+06) |
| **Branch** | `dev`, 4 commits ahead of `main` plus tonight's; **nothing pushed yet** |
| **App** | **stopped** — start it with `run.cmd` whenever you want it |

---

## The build sequence — 12 of 26 steps done

| Phase | | |
|---|---|---|
| **0** | 0.1 ✅ committed (`4dc929a`) | 0.2 open — cosmetic |
| **1** | ✅ all five — BOT - STAR's button price reaches the record and the books | §191 |
| **2** | ✅ all three — the ledger stops counting money it gave back | §192 |
| **3** | ✅ all three — prices stop flipping; a dead channel backs off | §192 |
| **4** | 4.1 (in part — see below), 4.2 | tests written |
| **5** | six frontend steps | located |
| **6** | 6.1 | tests written |
| **7** | 7.1–7.4 | |

Also committed tonight, outside the sequence: **§190**, the kookeey probe fix (`0b2ad3f`), and
`scripts/rekey_vault.py` (`7665d9b`).

### Migrations added tonight

`a7c3e5b91d24` buttons · `b8d4f6a20c37` one sale per number per buyer · `c1a7e3f95b62` channel
back-off. The chain is linear: **48 migrations, one root, one head, no forks.**

---

## Two decisions worth knowing before you read the code

**4.1 is being delivered in half, on purpose.** The plan asks for *one long-lived Telethon
client per connected account*. `worker._run` calls `asyncio.run(func(payload))` — **a new event
loop per task, closed when the task ends** — and a Telethon client belongs to the loop that made
it. Keeping one alive across tasks means first moving the worker onto a single persistent loop:
a much larger change, in the component §187 has just stabilised. What ships is the half that
removes the *hazard* — a per-account lock, so of the eleven call sites that open a seller
session no two can hold one `.session` file at once. The remaining churn is a cost, not a
corruption risk.

**6.1 is not just a delete.** `buyer_price_history` takes a row per country per pass, but that
history is what the Prices chart draws and what **B19** requires stay truthful — "only on a
change" alone leaves a chart unable to tell *unchanged* from *unobserved*. So: a row on
movement, plus a **daily heartbeat** row per country.

---

## Open, and needing you

- [!] **The kookeey exits are unproven, not broken.** `.env` is correct — the security name is
      byte-identical across all 226 sidecars. 211 of those sidecars carry the
      `KOOKEEY_AUTHPWD-…` *template* rather than a password, and §190 stopped the probe dialling
      it raw. Whether they now authenticate needs a real dial with the vault unlocked, which is
      your passphrase. **If the 208 flip to `reachable` on the next sweep, they were fine all
      along.**
- [!] **`unreachable` never meant dead.** `twofa_present` is 0 and `disposition` NULL on all 226
      rows — the app has never recorded a 2FA, banned or frozen verdict, because it never got
      through to ask. Most of the 187 are expected back as sold or banned, as the operator said;
      the point is that the app can finally sort them.
- [!] **Purge the two leaked strings from git history** — `git filter-repo` then a force-push,
      after which every machine re-clones. Destructive to shared history; yours to run.
- [ ] **A duplicate refusal names no number.** `⚠️ ⚠️ Error, the number is already registered.`
      parses as `duplicate` with no phone — it is only in the preceding outgoing message — so
      `_apply` drops it. Filed in `docs/TODO.md`.

## The machine bites

8 GB. **One suite at a time, and not beside the app.** Close Chrome before `npm run build`
(§164). Windows Defender scans every temp database the suite creates, which is why a full gate
takes ~25 minutes here rather than the documented ~9; an exclusion for the pytest temp directory
would fix that.

## If you are resuming after another power cut

1. Read the **Right now** table. A step marked `[~]` is where it stopped.
2. `git status`. Files marked `M` are the unfinished work — **do not discard them**.
3. `.venv/Scripts/python -m pytest -q` and `ruff check` before touching anything.
4. Continue from the `[~]` step.
