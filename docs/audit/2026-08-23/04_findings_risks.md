> **Frozen audit document.** Point-in-time audit of the predecessor system (SABA MoBeLa V0.1) taken 2026-08-23. Numbers and code references describe that system, not the app being built here. Kept verbatim as evidence — do not update. See [../README.md](../README.md) and [/docs/ANALYSIS.md](../../ANALYSIS.md).

# Audit Report 04 — Findings, Risks, and Recommendations

Companion to reports 01–03. These findings come from reading the code and
auditing the live data on **2026-08-23**.

---

## 1. General observations

1. **Well-engineered safety around a destructive action.** The biggest hazard in
   this system is that a bot-reply misclassification signs an account out and
   `log_out()` deletes the `.session`. The design mitigates it well: `unknown`
   default, dry-run default, "one number one offer", a per-buyer ledger, an
   explicit confirm modal, and archiving-to-`Sold` *before* logout. The
   classification marker lists are all operator-editable in `config.json`, which
   is the right place for a heuristic that must be tuned against real bot text.
2. **Atomic file discipline is consistent and correct.**
   `_write_meta`/`_atomic_write_json` (temp + rename), `_promote_session`
   (move rollback on failure), `sign_out_and_archive` (copy → logout → rollback
   on failure). The pair is never observed split across folders by the code.
3. **`Privious_AC` is a large uncurated archive** (451 pairs) that is easy to
   forget. It is not in the live pipeline, but it still holds credentials and
   should be treated with the same care as live inventory.

---

## 2. Data-integrity findings (live snapshot)

| # | Finding | Severity | Notes |
|---|---------|:--------:|-------|
| F1 | **15 orphan `.json` sidecars in `sessions/2fa`** (no matching `.session`). | Low | Sidecar without a session. Inert, but dead weight; likely remnants of failed clear-2FA/sign-out. Harmless as long as the accounts table lists by pair. |
| F2 | **11 orphan `.session` files in `sessions/_building`** (no sidecar). | Low | Expected staging leftovers (in-flight/abandoned registrations). Invisible to the table by design. Should periodically be cleaned or re-run. |
| F3 | **Non-ISO `reg_country` values** present (`107`, `117`, `70`, `78` as numeric ids); one account has `reg_country = ""`/`?` and `reg_outcome = "?"`. | Medium | `selling.country_of()` handles these (falls back to dial code, returns "" when ambiguous), so the country matrix is mostly reliable, but accounts with `?`/`""` country cannot be targeted per-country. Recommend a one-time fix-up of the affected sidecars. |
| F4 | **20 older Get2 sales lack a stored `price_usd`** — the price only exists inside the bot's `detail` line (`Price ( x.xx )`). | Medium | Recovery is a regex parse, and the parse is exact, but the money figure is only as durable as the free-text detail line. Older rows should be backfilled with a `price_usd` so accounting is not text-dependent. |
| F5 | **`sessions/Sold` (29) ≪ ledger sold count (72).** | Low | Expected (recent archive vs lifetime ledger). Not an error, but anyone reconciling money should use the ledgers, not the `Sold` folder. |
| F6 | **STTAR buyer configured with no ledger and no sales.** | Info | `sell_ledger.sttar.json` does not exist. Not a problem — just means it has never been used. |
| F7 | **7 accounts in `sessions/2fa` report status `Free`** (with `reg_outcome = 2fa_workable`). | Low | A `Free` status inside the `2fa` folder is slightly inconsistent (should it be `2FA`?). The folder already implies the lock; the status field is cosmetic here. |
| F8 | **`deleted/` folder is empty/reserved yet still present.** | Info | No issue; expected. |

---

## 3. Operational risks

### R1 — `log_out()` destroys the credential
A wrong `sold`/`duplicate` verdict permanently loses the account. Mitigations in
place (see 01-G1) are good, but the system still relies on the operator keeping
the **`selling_*_markers`** list accurate. Recommendation: after any buyer
changes its reply format, run **one dry-run** and inspect the transcript before a
live run; add/remove markers in `config.json` accordingly.

### R2 — 2FA-password gap blocks sales
Live ledger shows **"buyer asked for this account's two-step password and none is
stored for it"** as a concrete failure mode (2× on the TGLion ledger, plus sold/unknown
rows affected by missing OTP). Accounts with `twoFA` set but no stored password
cannot be sold to a buyer that checks the cloud password. Recommendation:
audit `sessions/active` for accounts whose `twoFA` is non-empty and whose password
is missing, and clear/supply those 2FA passwords proactively.

### R3 — OTP read failures cost money, not accounts
`unknown` entries like "no login code arrived in 1 attempt(s) of 25s" and "gave up
after 420s" mean the number was spent to Telegram but the code was never read, so
the account could not be sold in that run. These stay signed in and can be retried
(that is what `Also offer numbers this buyer has already seen` / `retry_tried` is
for), but repeated OTP failures may indicate a broken SMS/activation provider for
those countries — worth watching the `unknown` rate per country.

### R4 — Country targeting is weakened for ambiguous numbers
NANP `+1` numbers (twenty-odd possible territories) and sidecars with numeric
`reg_country` codes cannot always be told apart for the country matrix unless the
sidecar has a real ISO code. The code correctly refuses to guess (returns `""`),
so those numbers are only offerable in an "all countries" run, not a targeted
country run.

### R5 — A single exit/proxy store can concentrate risk
All selling traffic currently proxies through the configured exits. A sustained
proxy failure turns every sale into `unknown`/`failed`. There is a proxy stock +
redact + substitute mechanism, so the operational ask is to keep the exit pool
healthy and monitor the `failed`/`unknown` rate.

### R6 — Historical archive contains live credentials
`Privious_AC` (451 pairs) holds fully valid `.session` credentials. If it is on
the same machine with no separate protection, a single compromise exposes
hundreds of accounts. Recommend: keep it out of the working path, consider
moving it to an encrypted/off-site archive, and never let it be picked up by a
sell run (it is already outside the product folders).

---

## 4. Recommendations (priority order)

1. **Backfill `price_usd`** for the 20 older TG Get2 sold rows by parsing their
   stored `detail` line, so the ledger is self-consistent without text parsing.
2. **Audit and normalize `sessions/2fa`** — reconcile the 15 orphan `.json`
   sidecars (archive or delete), and fix the 7 `Free`-status entries to `2FA`.
3. **Fix the `reg_country`/`reg_outcome` anomalies** in `active` (the `?`/``
   entries and numeric country codes) with a small script that corrects ISO codes
   from the dialling number where unambiguous.
4. **Clear/supply 2FA passwords** on sellable `active` accounts that have
   `twoFA` set but no stored password, to remove the most common recurring
   failure.
5. **Adopt a dry-run ritual** for each buyer and after each buyer reply-format
   change; keep the marker lists versioned in `settings/config.json` (they
   already live there).
6. **Secure / relocate `Privious_AC`** off the working path (encrypted archive)
   to reduce blast radius if the machine is compromised.
7. **Housekeeping:** periodically clear `sessions/_building` of stale staging
   `.session` files (those whose claim has expired and that will never be
   resumed), and treat `2fa/.dead_session` / `.code_hash` markers as informational.

---

## 5. Conclusion

The system is mature and unusually careful around the destructive selling step:
files are written atomically, accounts are only promoted when **proved** to sign
in, and the one-way sign-out door is gated behind a strict default-and-confirm
design. The live inventory (107 sellable pairs in `active`, 34 in `keep`, 113
password-locked in `2fa`) is healthy and pair-clean. The main opportunities are
**data hygiene** (orphan sidecars, non-ISO country codes, missing `price_usd`,
2FA-password gaps) rather than structural flaws. With the recommendations above
addressed, the pipeline is positioned to sell reliably and accountably.
