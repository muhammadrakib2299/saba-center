# TODO

The live work list. `ROADMAP.md` records *phases and why*; this records *what is open right
now, in order*. Every session updates both this file and `SESSION.md` — a session that
changed the code and left this stale has not finished.

Status: `[ ]` open · `[~]` in progress · `[x]` done this session · `[!]` blocked on the operator

Last updated: **2026-08-25** (SESSION.md §24)

---

## 🔴 Blocking everything — fix first

- [!] **The SOCKS5 exit rejects our credentials.** `gate.kookeey.info:1000` answers
      `auth_failed` — *"SOCKS5 authentication failed"*. **All 31 accounts share this one
      exit**, so nothing can be verified, priced, or sold until it is fixed. Renew or
      re-issue the kookeey subscription, then hit **Settings → Exits → Check** and look for
      `reachable`. Found 2026-08-25 by the new probe; the old TCP-connect check reported
      this exit as healthy because port 1000 still accepts a socket (**R5**).

- [!] **Verify the 31 re-imported accounts.** They are all `unverified` after the vault
      reset. Several were sold in the previous database and will come back dead — that is
      information, not a failure. Blocked on the exit above.

- [!] **Reconnect the seller Telegram account.** `+8801611345818` was lost with the reset.
      Settings → Connected accounts. Nothing can be sold or priced without it.

---

## 🟠 Next code work

- [ ] **Drop TG-Lion's `press` step from the seeded dialogue.** §24 observed the real sale:
      number → code → receipt. There is **no *Sell Account* button in the flow at all**, so
      the seed's `{"step": "press", "button": "Sell Account"}` should be removed, not made to
      work. (The `click()` seam stays — the price menu still uses it.)

- [ ] **Send the login code as part of `submit_account`.** The dialogue models "send the
      number" but nothing sends the code that both bots then wait for. `read_login_code`
      exists but is wired only to the by-hand path. Without this an automated run stalls
      after the number.

- [ ] **Switch TG-Lion's price command to `/start`.** `/start` returns the payout list
      **directly, with no menu** (§24). `commands["prices"] = "/list"` is the only reason the
      Sell-button dance is needed. Also: pressing Sell emits `/start` as **text** — it is not
      an inline callback, so the model behind `SellerSession.click()` is wrong even though the
      result is right.

- [ ] **Routing must handle "this buyer does not want this country today."** TG GET has
      dropped **CU, FJ and GB** — 13 of the operator's 31 accounts — since §15, when it bought
      Cuba at $0.35. Best-buyer routing currently compares prices; it also needs to treat
      *absent from the list* as "not buying", distinct from "pays less".

- [ ] **Read prices from `TG-Lion We buy from you`** (209,560 subscribers) — the payout list is
      posted there, so prices can be refreshed with **no message sent to the bot at all**.
      A `BuyerChannel` row already models this.

- [ ] **Phase 2 — the admission report.** Replace "31 imported ✅" with a verdict panel:
      `31 imported → 3 sellable · 24 dead · 2 banned · 1 needs 2FA · 1 unreachable`. Plus a
      per-account **sell-readiness checklist** composed from facts already stored: alive ·
      credentials present · exit healthy · 2FA gap closed · country resolves · a buyer wants
      it at a price. This is the "is it ready to sell?" answer in one place.

- [ ] **TG-Lion per-country wait time.** `buyers.py:51` seeds `verification_seconds=None`,
      and `manual_sales.py:186` therefore books a TG-Lion hand sale with **no deadline at
      all** — nothing will ever flag it as overdue. Seed the known waits and give the
      hand-sale drawer a wait-time field. Until then SESSION.md §19's own runbook step
      ("record the TG-Lion $0.50 sale **with the 18-hr deadline**") is impossible in the UI.
      **§24 widened this:** the completed **DE** sale also carries `Country wait time: 18 hrs`
      at $1.30, so waits are common, not a Fiji quirk.

- [ ] **No UI drives a buyer reconcile.** `POST /buyers/{key}/reconcile` and
      `…/reconcile:preview` are implemented and tested, but nothing in `app/web` calls
      either — the Prices paste box ingests *price lists*, not sale messages. A paste box on
      the Sales screen mirroring the Prices one closes it. CLI-only today:
      `python -m app.server.cli reconcile --buyer <key> --file <messages.txt>`.

- [ ] **A "record only" escape hatch for hand sales.** `ManualSell.tsx` now always sends
      `sign_out: true`; there is no way to record a sale without destroying the credential,
      including when the account was already signed out elsewhere. The backend still accepts
      `sign_out=false` — only the UI stopped offering it.

---

## 🟡 Phase 3 and smaller

- [ ] **`FROZEN` account state.** `VerifyOutcome` is `ALIVE / DEAD / BANNED / NEEDS_2FA /
      UNREACHABLE`; Telegram's frozen-but-not-banned state has no representation and
      currently reads as `ALIVE`. Needs one real observation before the error class is
      guessed at.

- [ ] **`doctor` should fail on Telethon's own warnings.** It prints
      `Failed to load SSL library` and `cryptg not installed … falling back to (slower)
      Python encryption`, then reports **"no problems found"** — because it only
      import-checks and those go to stderr from inside Telethon. Same blind spot §11 built
      `doctor` to prevent. All 31 accounts are doing AES in pure Python.

- [ ] **Align the venv with CI.** Local Python **3.14.3** vs CI's **3.12** (ruff targets
      `py312`); `python-multipart` **0.0.32** installed vs **0.0.20** pinned. Decide which
      way each moves.

- [ ] **Probe duplicates too.** Preview skips the exit probe for pairs already in inventory,
      so a folder of known numbers reports nothing about their exit. Arguably it should.

---

## 🔵 Open questions — need observation, not code

- [x] **Q6 — the submission format. ANSWERED 2026-08-25 (§24).** Both bots take the **bare
      number as plain text**, then the **login code as a second message**. Observed live:
      TG GET `+963992400915` → *"The code sent to number …"*; TG-Lion `+4915157863848` →
      `92541` → *"Account Received completed … Sell price: 1.3 USD … wait time: 18 hrs"*.
      Two corrections fall out of it, both now code work below.

- [ ] **Q13 — the NewOne mini-app.** Automated settlement stays off until its API is
      observed rather than guessed (**D20**).

---

## ✅ Done recently

- [x] **The three buyers observed directly** (§24) — every command, menu and reply captured;
      **Q6 answered**; balances read live (TG-Lion 27/$17.65, TG GET 32/$18.53, **$36.18 held**);
      all 31 accounts priced at both buyers (**$20.55 ceiling** if every one still signs in).
      Prices proved **stable intraday** — capacity is what moves.

- [x] **Import admission checks, Phase 1** (§23) — sidecar completeness (`api_id`/`api_hash`
      required, undialable pairs quarantined instead of imported) and a real SOCKS5
      handshake probe replacing the TCP connect, wired through preview, the ops check, and
      the circuit breaker. Found the live exit outage above.
- [x] **Fresh vault + new passphrase** (§22) — 31 accounts preserved through the reset;
      28 of them existed nowhere but the vault.
- [x] **CI back to green** (§21) — `ruff format --check` had never been run.
- [x] **Four defects in the inline-button / safe-mode / wait-time work** (§21).
