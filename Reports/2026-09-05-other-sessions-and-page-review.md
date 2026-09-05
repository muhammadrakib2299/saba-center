# Why TG GET refuses accounts the app already signed out of, and a review of six screens

*2026-09-05. Read-only forensics on the live database plus a code walk of both selling paths.
Nothing was changed.*

## 1. The refused accounts: the app's sign-out is not the problem

The operator saw three TG GET refusals in the connected account's chat history:

> ❗️ Cannot verify the account with number +34631619285, you have an active session you
> haven't logged out from. Please wait 24 hours to verify the number ⏰

and concluded that the app leaves its own session signed in after a sale. The record says
otherwise, for all three and for every other refusal in the last fourteen days.

### What the database shows

Run 25 (TG GET, 9 accounts, 2026-09-05 08:14–08:17 UTC):

| phone | handover ack | our sign-out (settled_at) | gap | blocked by buyer | other sessions at last verify |
|---|---|---|---|---|---|
| +5588988667279 | 08:15:11 | 08:15:19 | 8 s | 09:15:22 | 1 |
| +34632922924 | 08:16:37 | 08:16:40 | 3 s | 09:16:45 | 1 |
| +34631619285 | 08:16:49 | 08:16:53 | 4 s | 09:16:57 | 3 |

Every one has `offers.signed_out = 1`, an archive manifest, and an `account_events.signed_out`
row written by settlement seconds after the receipt. The buyer refused an hour later, at the end
of its verification window. The session it found was not ours.

All app and hand sales, last 14 days, by how many *other* sessions were live at the last
verification:

| buyer | other sessions | paid | blocked | still open | total |
|---|---|---|---|---|---|
| TG GET | 0 | 4 | 0 | 6 | 10 |
| TG GET | 1–3 | **0** | **6** | 11 | 17 |
| TG-Lion | 0 | 4 | 0 | 27 | 31 |
| TG-Lion | 1–14 | 0 | 0 | 12 | 12 |

The split is perfect: no sale with another session on the number has been paid; every blocked
sale had one. TG-Lion has refused nothing so far, but has also paid for none of those twelve.

### What the other session is

A resold account carries the registrator's login, and sometimes an earlier buyer's attempt.
`verify_account` reads `authorizations()` and stores only the *count* (`accounts.other_sessions`);
the device, app, IP and creation date the API returns are thrown away, so nobody can tell a
registrator's emulator from a rival buyer.

Telegram's own rule is the reason the buyer says "24 hours": a session younger than 24 hours
cannot terminate other sessions (`FRESH_RESET_AUTHORISATION_FORBIDDEN`). The buyer's session is
minutes old when it checks, so it must wait a day before it can take sole possession. The same
rule binds us: the stock's own session can only sign the others out once *it* is a day old.
Stock is young — `register_time` on today's sellable rows is 6–24 hours before the sale.

### Where the product is wrong today

1. **A run hands over accounts it knows are shared.** `selling.py` candidate selection checks
   availability, country capacity and dead exits, never `other_sessions`. Seventeen TG GET
   hand-overs in two days went to a buyer whose seed says `requires_sign_out=True`, and none has
   paid.
2. **The UI blames our sign-out.** Sales `Window` column reads *"blocked · sign out"* with the
   tooltip *"The buyer will not verify while your session is still live — sign the account out"*;
   the sold-inventory `Paid` pill says the same; `reconciliation._apply` sets
   `offer.sign_out_required = True` on a BLOCKED event even when `signed_out` is already true.
   This wording is exactly what sent the operator looking for a sign-out bug.
3. **Nothing can act on the count.** D46/Q10 decided *counted, not killed*. The hand-sale drawer
   says *"Wait for it to drop, or sell to a buyer that does not check. We cannot close it."* The
   count never drops on its own: the registrator's session does not log itself out.
4. **The count is stale by design.** It is as old as the last verification; a run does not
   re-read it even though it opens the account's own client before the first message.

### The safe moment D46 asked for exists

D46 closes with: *"if Q10 is ever revisited… resetting belongs before the hand-over and never
after it."* The run already opens `account_client` before `submit_account`, and the hand-sale
drawer reaches Telegram at step 2 before the number goes out. Both are before any buyer has a
session, so `auth.resetAuthorizations` there cannot touch a buyer's credential; the only sessions
it can end are the registrator's and any earlier failed attempt, which the buyer will terminate
itself 24 hours later anyway.

### Proposed workflow (both paths)

**Before the number goes out — "take sole possession":**

1. Re-read `authorizations()` on the live client (fresh, not the stored count). Store the
   device / app / IP / created date per session on the account (no secrets in it).
2. If others exist and the buyer requires sole possession: call `auth.resetAuthorizations`,
   re-read, and only proceed when the count is 0. Audit line per attempt. Gated exactly like the
   sign-out: never in a dry run, under the run's confirm token or the hand-sale's, and behind a
   new permission key (`accounts.end_sessions`, owner/admin).
3. On `FreshResetAuthorisationForbidden`: the account is not yet ours alone. Skip it with a
   reason that names the date (`current.date_created + 24h`), set the **Waiting** fate with that
   date, and let a daily job release it: re-verify, reset, back to sellable. This is the fate
   the docstring says "is expected to end".
4. For a buyer that does not require sole possession: offer anyway, but say so on the row.

**After the sale: unchanged.** Settlement signs out within seconds today and must never reset
after the hand-over.

**The blocked sale:** rename the state. The buyer is waiting on *another device*, not on us.
`blocked · sign out` becomes `blocked · another device` with the retry time
(`blocked_at + 24h`, which reconciliation already stores as the new deadline). Drop the
`sign_out_required = True` write in the BLOCKED branch when `signed_out` is already true.
Reconciliation should read the retry: TG GET re-verifies after its 24 hours, and the six
open blocks (first retry due 2026-09-05 20:41 UTC) will show whether it then pays.

**Decision needed:** this reverses Q10. The evidence for doing it is the table above; the cost
is that a registrator's or a rival buyer's session on a number in our stock is ended by us
rather than by the buyer a day later.

## 2. The six screens

### Dashboard
Five tiles, four panels, all polling at 30–120 s. Gaps: no "money at risk" figure although
blocked and other-session sales are exactly that; the *Needs attention* tile does not count
accounts with other sessions; "Received today" is a rolling 24 h (TODO); no default seller is
named (TODO). Add one tile: **Blocked or shared** — sales waiting on another device, with the
next retry time — and make *Sellable now* subtract accounts that are not alone.

### Inventory, sold view
Paid / How / Window columns exist. The `Paid` pill's blocked tooltip is wrong (see §1). The
receipt endpoint exists and is reachable from nothing. Add a *Retry at* column for blocked rows
and a row action "Re-check sessions" (a verify) so the operator sees when the other device left.

### Inventory, Waiting
Six rows: four are TG GET `needs_2fa` verdicts (the account has a cloud password the sidecar did
not mention), two are abandoned hand-sales. The gaps:

- `twofa_present` is only ever written by the importer. A verification that returns
  NEEDS_2FA moves availability to `locked_2fa` but never records that a password exists, so the
  R2 readiness check ("a cloud password is set and we do not hold it") stays green for them.
- The Waiting fate stores its date in a free-text note; nothing watches it.
- There is no in-app path to clear a cloud password. The gateway knows `SessionPasswordNeeded`
  and can read the hint, and Telethon exposes `account.resetPassword` (a 7-day timer) and the
  recovery-email path. A "clear 2FA" workflow is on the roadmap's *later* list.

Best path to make these sellable: at verification, when NEEDS_2FA comes back, set
`twofa_present = True`; give Waiting a real `waiting_until` column; add **Reset the cloud
password** (`account.resetPassword` → `until_date` → Waiting until then → a job that finishes
the reset and re-verifies). One account at a time, audited, never bulk.

### Prices
Server side is already near-real-time: channels every 60 s (incremental), bots hourly, refresh
on demand; a failed parse never overwrites (B29). What is not real-time is the screen:

- The page polls every 120 s, so a channel post can be two minutes old on screen while the
  server had it in one. Poll at 30 s while the tab is visible, or push. The WebSocket in
  API.md §7 is specified and unbuilt; server-sent events for `price.updated` and `price.alert`
  are the smallest version of it and the UI already falls back to polling.
- No trend. 16,496 `buyer_price_history` rows since June are read by nothing. A
  `GET /prices/history?buyer&country&days` endpoint would give each matrix cell a sparkline
  and a "changed 12 min ago ▲ +0.10" mark.
- All 232 countries render at once, with $0.00 drawn as a price (TODO). Default the view to
  countries where we hold stock, with a toggle for the rest.
- Freshness is per buyer in the header; per cell it is a tooltip. Colour the cell by age
  bands (fresh / hour / day / stale) and show the arrow of the last move.

### Sales
The user asked for a price up-and-down chart. Two series answer the question "what is a
country worth over time": the buyer's advertised price (`buyer_price_history`) and what we were
actually paid (`sales.price_cents` by day). Draw them as one area line per buyer for the chosen
country with sale dots on it, one axis, and a small-multiples row for the top countries. Data
already exists; it needs the history endpoint above and a country picker on the page.

The table: add *Retry at* for blocked rows, a *Sessions* column (0 / n at hand-over) so the
correlation in §1 is visible on the page, and a "paid within" duration to show which buyer is
fast. The tiles: *Pending* should split into waiting-on-buyer and waiting-on-another-device.

### Teams
The page says it: *"Grouping and nothing more: a permission belongs to a person, never to a
team."* A team changes what a person is called and nothing else, which is why it feels useless.
Two honest options:

1. **Fold it.** Keep `teams` as a free-text label on the user row, shown on Users, and delete
   the page and the member drawer.
2. **Give it a job.** A team owns Telegram accounts and buyers: members see and sell only their
   team's stock and their team's sales, the seller picker is scoped, and reports roll up per
   team. That is real tenant isolation inside one installation.

For one operator today, option 1. Option 2 only when a second person actually sells.

### Settings
Ten keys in three sections (Safety, Security, Backup). Missing, in order of value:

- **Selling policy**: require sole possession before hand-over (the §1 switch), skip shared
  accounts in runs, the per-buyer tolerance.
- **Prices**: channel cadence, bot cadence, the stale window, alert thresholds (the 30% drop is
  a constant).
- **Notifications**: which notices are critical, and a quiet-hours window.
- **Restore**: backups run daily; there is no restore screen.
- **Diagnostics**: worker heartbeat (a job that silently stops is a TODO), disk, DB size, last
  migration.

## 3. Enterprise gaps, ranked by money

1. Sole possession before hand-over (§1). Every other item is smaller than this one.
2. Blocked sales that name the real cause and their retry time.
3. Cloud-password reset for the Waiting rows.
4. Price history endpoint, trend chart, faster refresh, stock-first matrix.
5. Session detail (device / app / IP / created) on the account, so "who else is signed in" is
   an answer rather than a number.
6. A worker heartbeat and a restore screen.
7. Teams folded into a label until a second seller exists.
