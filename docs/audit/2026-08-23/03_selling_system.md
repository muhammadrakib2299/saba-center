> **Frozen audit document.** Point-in-time audit of the predecessor system (SABA MoBeLa V0.1) taken 2026-08-23. Numbers and code references describe that system, not the app being built here. Kept verbatim as evidence — do not update. See [../README.md](../README.md) and [/docs/ANALYSIS.md](../../ANALYSIS.md).

# Audit Report 03 — The Automatic Selling System (end-to-end)

This document walks the complete selling automation, from the GUI button to the
buyer bot reply and the archived sold record. Code lives in
`src/local/selling.py`, `src/local/accountswork.py` (`_handle_sell`), and the
GUI in `web/js/account.js` / `web/js/accountTable.js`.

---

## 1. The players

| Player | Identity | Role |
|--------|----------|------|
| **Seller** | `+8801611345818` (`@Mdrakib5561`), `settings/seller/seller.session` | The operator's OWN account that owns the conversation(s) with the buyers. It is **not** one of the accounts being sold. |
| **Buyers** | `@TGLionAPI_bot`, `@tg_get2_bot`, `@STTAR1_BOT` | The bots that buy numbers, each keeping its **own ledger**. |
| **Inventory** | `sessions/active/` | The 107 sellable pairs offered one at a time. |
| **Archive** | `sessions/Sold/` | Copy of each sold pair kept before logout. |

## 2. Safety design (the defaults that keep accounts from being lost)

- **Dry run by default** (`selling_dry_run` true → talks to the bot but signs
  nothing out).
- **Batch limit defaults to 1** (`selling_batch_limit`), and the first run should
  be a dry run: the bot's wording is unknown until one real transcript has been
  seen, and the classification markers are guesses until checked.
- **`unknown` is the default verdict.** Anything the classifier has not been
  taught to read is "unknown", which **keeps the account signed in** and shows
  the operator the text.
- **The one-way door.** Only `sold` and `duplicate` trigger
  `sign_out_and_archive`. Because Telethon's `log_out()` **deletes the
  `.session`**, a wrong `sold`/`duplicate` guess costs the account, not a retry.
  This is why the run is confirmed in words that say exactly what is lost.

## 3. The GUI entry point

`web/js/account.js` — `SellAccountsNow()`:

1. Reads the current `active` selection (`getActiveAccounts()`).
2. Calls `eel.SellerStatus()`; if no seller is signed in, it stops and tells the
   operator to sign the seller in first (the "Seller" button — two-step with the
   code on the operator's phone; the backend never sees it).
3. Calls `eel.SellBuyers(accs, FOLDER)` → backend `overview()` computes, **per
   buyer**, how many of the selected numbers that buyer would really take (its
   own ledger decides) and the per-country breakdown.
4. `ShowSellDialog()` renders the **Buyer × Country matrix**: one row per
   country, one column per buyer, each cell = the offerable count for that buyer,
   and each cell is a button that sets buyer + county + limit in **one click**.
   The best buyer per row is marked.
5. On "Sell", the box ships `WS_SendParam('SellAccounts', accs, {...})` with
   `limit` (= the whole offerable under the current pick), `dry_run`, `buyer`,
   `countries`, `sell_all: true`, and `retry_tried`.

A live (non-dry) run is confirmed by a modal that spells out: "It runs
automatically, one after another, until every offered account has been sold (or
refused) — signing each sold one out, keeping its files in sessions/Sold, and
refreshing the table. Each confirmed sale signs that account out and DELETES its
session file. This cannot be undone."

## 4. Backend dispatch

- `web → WS_SendParam` is handled in `accountswork.py`; action `"SellAccounts"`
  → `_handle_sell(pairs, folder, log_id, param)`.
- `_handle_sell` wraps `selling.sell_accounts(...)` in a background task and
  manages the task lifecycle (per-account progress pushed as toasts, one final
  `SellResult` pushed when the batch ends).

## 5. Core loop: `selling.sell_accounts()` + `_sell_one()`

For each account in the batch:

1. **Dedup check** — `already_tried()` / sold/in-flight ledger check. "One
   number, one offer" unless `retry_tried` is set (e.g. after a proxy repair).
2. **Open the client** as the seller with the account's device fingerprint and
   proxy (the live exit secret is substituted back in at dial time).
3. **Send the number to the buyer** using that buyer's `sell_command`
   (e.g. `/sell +<number>`).
4. **`_await_reply`** — wait for and collect the bot's response.
5. **`_sell_one` protocol per verdict:**
   - **sold** → note the sale in the buyer's ledger (with `price_usd` where the
     bot line carries it); **sign_out_and_archive()**.
   - **duplicate** → the buyer already holds it; per `selling_signout_already_sold`
     (true) still **sign_out_and_archive()**, because the number is spent for
     this buyer.
   - **failed** → no sign-out; account stays in `active` (e.g. "phone number
     capacity for this country is full", or "buyer asked for the 2FA password and
     none is stored").
   - **unknown** → no sign-out; leave signed in, show the operator the text for
     a future classifier marker.
   - **country_full** → stop this buyer early (see §7).
   - **blocked** → account has uncleared sessions; no sign-out.
6. **`price_in()`** parses `Price ( x.xx )` from the confirm line for the records
   and the final tally. At batch end, `_attach_price_summary` totals per-country
   and grand earned.

**Timeouts/attempts.** OTP read is bounded by `selling_code_attempts` (3) ×
`selling_code_wait_seconds` (40 s). An account whose code never arrives is left
signed in and stays in `active`, counted as unknown/failed, not signed out.

## 6. Classification: `selling.classify()`

Order of marker tests matters (`selling_*_markers` in config, with defaults):

1. **duplicate** markers first (a duplicate line also contains "already", which is
   itself a failure word — testing failures first would swallow the whole
   duplicate category and accounts would never be signed out).
2. **failed** markers (e.g. "failed to add the account").
3. **sold** markers.
4. else → **unknown**.

So one bot reply maps to exactly one of: `sold`, `duplicate`, `failed`, `unknown`
(plus the run-level `blocked`, `country_full`, `stopped`, `skipped_already_tried`).

## 7. Country-full flow (the only mid-run stop)

If the buyer replies that the country is full (e.g. "Error, phone number capacity
for this country is full!"), the run stops early. `account.js -> ShowSellResult`
detects `country_full` and opens a **"Country is full" modal** so the operator can
pick a **different buyer** and press *Continue selling*. The remaining accounts
are re-offered to the new buyer with `countries: []`, `sell_all: true`, and
`retry_tried: true` (country-full is not a permanent mark — those numbers can
still sell to another buyer).

## 8. `sign_out_and_archive()` — the one-way door

1. Ensure `sessions/Sold/` exists.
2. **Copy** the whole account file set (`.json` + `.session` via `_sidecars()`)
   into `Sold/` while the session is still authorised — because `log_out()`
   will delete the `.session` DB, so the archive copy is the only thing that
   survives to document the sale.
3. **Log out** from the active pair via `sign_out_and_erase()`.
   - If the logout fails, the archive copy is **rolled back** (deleted) so two
     folders never claim the same number, and the active pair is left for a retry.

## 9. The Sold view (`accountTable.js` -> `AccLoadSold` / `AccBuildSoldTable`)

- `eel.SellLedger()` → `selling.sold_ledger()` returns `{totals, rows}`.
- Stats cards: **Total sold**, **Total earned**, **Priced**, plus one card per
  bot that actually sold (count + $).
- Table rows: SL, Number+Country, Bot, Price, Sold-on, **Verification
  deadline** (from the bot's "auto-verified after N seconds" line) with a
  Verified ✓ / Pending pill, and a **Receipt** button that shows the raw bot
  confirmation.

## 10. Data flow summary

```
Active table selection
        │  eel.SellBuyers()          (overview: per-buyer offerable, per-country counts)
        ▼
[Sell dialog: Buyer × Country matrix] ── click → buyer + country + limit
        │  WS_SendParam('SellAccounts', accs, {dry_run, buyer, countries, sell_all})
        ▼
accountswork._handle_sell ──▶ background task ──▶ selling.sell_accounts
                                                      │ per account
                                                      ▼
                                     _sell_one: dup check → send │ wait reply → classify
                                                      │
                                        sold / duplicate ──▶ buyer ledger note + sign_out_and_archive
                                        failed/unknown ──▶ stays signed in in active
                                                      │
                                                    SellResult ──▶ toasts + final modal
```

## 11. Observed runtime evidence (live ledgers)

- **TG Get2** (`sell_ledger.json`, 90 offers): 62 sold, all priced (42 with
  `price_usd` stored, 20 priced only in the detail line), 14 unknown (e.g. "no
  login code arrived", "gave up after 420s"), 13 failed (e.g. "country full",
  "buyer asked for 2FA password and none is stored"), 1 country_full.
- **TGLion** (`sell_ledger.tglionapi.json`, 13 offers): 10 sold, 2 failed (both
  "buyer asked for this account's two-step password and none is stored"), 1
  unknown.
- **STTAR**: configured, never used.

The two "needs 2FA password" failures are the clearest signal: accounts in
`sessions/active` whose `twoFA` is not empty and whose password is not stored
cannot be sold to a 2FA-checking buyer until the password is supplied.
