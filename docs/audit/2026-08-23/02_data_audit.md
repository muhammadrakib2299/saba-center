> **Frozen audit document.** Point-in-time audit of the predecessor system (SABA MoBeLa V0.1) taken 2026-08-23. Numbers and code references describe that system, not the app being built here. Kept verbatim as evidence — do not update. See [../README.md](../README.md) and [/docs/ANALYSIS.md](../../ANALYSIS.md).

# Audit Report 02 — Data Audit (Inventory, Integrity, Sidecars, Ledgers)

Audit snapshot taken **2026-08-23** while the app server was verified running on
`http://127.0.0.1:7777`. Counts below were computed by walking the live
`D:\Saba Mobela working\sessions` tree and parsing the JSON artifacts.

---

## 1. Inventory by folder

### 1.1 `sessions/active` — the sellable input
- **107 `.session` + 107 `.json` = 107 complete pairs.**
- Orphan sessions: **0** · Orphan jsons: **0** · Broken json: **0**
- Status distribution: `Alive` **74** · `Free` **32** · `adopted` **1**
- `reg_outcome` distribution: `adopted` 49 · `registered` 56 · `2fa_workable` 1 · `?` 1
- Countries present (top): th 21, sy 12, `107` 10, ve 8, `70` 7, cu 5, fj 5, gb 16, ...
- **Integrity: clean.** Every session has its sidecar and vice versa.

### 1.2 `sessions/2fa` — finished but password-locked
- **113 pairs** (113 `.session` + 128 `.json`), plus an extra **1 `.code_hash`**,
  **15 `.dead_session`** markers and **1 `.md`**.
- Orphan sessions: **0** · **Orphan jsons: 15** (sidecar without a session):
  `31648564057`, `33620476211`, `33637473292`, `33646181077`, `33651705363`,
  `33660072617`, `33774206481`, `380969734014`, `4915238790977`, `5511962078919`,
  `5585992530597`, `5804244951256`, `584244025531`, `584246461333`, `66932204811`
- Status: `2FA` 120 · `Free` 7 · `Dead` 1
- `reg_outcome`: `2fa` 121 · `2fa_workable` 7
- Countries: th 44, br 21, mx 20, us 9, ca 9, gb 6, fr 5, ve 7, gy 2, ...

### 1.3 `sessions/keep` — withheld / not-for-release
- **34 pairs** (34 + 34). Status: all `Free`. `reg_outcome`: `registered` 24 ·
  `adopted` 10. **Integrity clean.**

### 1.4 `sessions/Sold` — archived sold accounts
- **29 pairs** (29 + 29). Status: `Free` 19 · `Alive` 10.
- `reg_outcome`: `adopted` 16 · `registered` 13.
- Countries: `117` 10, mx 5, br 8, ve 3, us 1, ca 1, ua 1.
- **Integrity clean.**

### 1.5 `sessions/Privious_AC` — historical archive (nested)
- **451 pairs** total, across two nested subfolders:
  - `Privious_AC/active/` and `Privious_AC/2fa/`, each holding `.session` + `.json`
    side-by-side.
- Orphan sessions: **0** · Orphan jsons: **0** · **Integrity clean.**
- This is the pre-curated "previous accounts" archive and is **not** part of the
  live sell pipeline input (it is not one of the current product folders).

### 1.6 `sessions/_building` — staging (NOT product)
- **11 orphan `.session` files with 0 `.json`**: `19026226288`, `19059286282`,
  `447427392558`, `447706634902`, `524781106455`, `526182302824`,
  `526651469048`, `584242980203`, `584249291894`, `66615186379`, `66929592259`.
- This is **expected**: these are in-flight/abandoned registrations whose code
  was never proved, so no sidecar was written yet. They are invisible to the
  accounts table by design.

### 1.7 `sessions/deleted`
- Empty (no pairs). Reserved for flows that no longer exist.

---

## 2. Summary table

| Folder | Sessions | Jsons | Pairs | Orphan s | Orphan j | Status breakdown |
|--------|---------:|------:|------:|---------:|---------:|------------------|
| `active` | 107 | 107 | 107 | 0 | 0 | Alive 74 / Free 32 / adopted 1 |
| `2fa` | 113 | 128 | 113 | 0 | 15 | 2FA 120 / Free 7 / Dead 1 |
| `keep` | 34 | 34 | 34 | 0 | 0 | Free 34 |
| `Sold` | 29 | 29 | 29 | 0 | 0 | Free 19 / Alive 10 |
| `Privious_AC` | 451 | 451 | 451 | 0 | 0 | (nested 2fa/active) |
| `_building` | 11 | 0 | 0 | 11 | 0 | staging |
| `deleted` | 0 | 0 | 0 | 0 | 0 | — |
| **Live sellable** | **107** | **107** | **107** | — | — | — |

Live sellable input = `active` (107). `2fa` + `keep` are deferred/withheld.

---

## 3. Sell ledgers (`settings/seller/`)

Each buyer keeps its **own** ledger. Keys are phone numbers; values carry
`verdict`, `detail` (the bot reply), `at` (timestamp), and optionally `price_usd`.

### 3.1 `sell_ledger.json` — @tg_get2_bot (TG Get2)
- Entries: **90** (one offer per number — "one number, one offer" dedup rule)
- Verdicts: **sold 62** · unknown 14 · failed 13 · country_full 1
- Earned: explicit `price_usd` = **$28.48** (42 entries)
- Earned: price found only by parsing the bot's `Price ( x.xx )` line = **$11.24**
  (20 entries; these older entries lack a stored `price_usd` field)
- **Combined earned ≈ $39.72** · Priced sales: all 62 sold are priced one way or
  the other; **0 unpriced sold**.
- Sales by date: 2026-08-10 (21), 2026-08-13 (11), 2026-08-14 (6),
  2026-08-15 (3), 2026-08-23 (21).

### 3.2 `sell_ledger.tglionapi.json` — @TGLionAPI_bot
- Entries: **13** · Verdicts: **sold 10** · unknown 1 · failed 2
- Earned explicit `price_usd`: **$5.30** (10 entries, 0 parsed)
- Sales by date: 2026-08-23 (10).

### 3.3 `sell_ledger.sttar.json` — @STTAR1_BOT
- **Does not exist yet.** STTAR is fully configured in `config.json` but has zero
  offer history — it has never been used.

### 3.4 Ledger ↔ archive reconciliation
- Total confirmed sales across both ledgers = **72** (62 + 10).
- `sessions/Sold` archives only **29** pairs.
- This mismatch is **expected**: the ledgers accumulate every confirmed sale over
  days and across the old `Privious_AC` history, while `Sold/` holds the active
  copies archived during *recent* runs (the historical sold records live in
  `Privious_AC`). The ledger is the authoritative sales record; `Sold/` is the
  recent file archive. Note 20 older Get2 sales store **no `price_usd`** — they
  are only reconstructable by parsing the stored bot `detail` line.

---

## 4. Seller account

File: `settings/seller/seller.json` (+ a `seller.session` present — the seller is
signed in and ready).

| Field | Value |
|-------|-------|
| phone | `+8801611345818` |
| authorized | `true` |
| user_id | `1425822773` |
| username | `Mdrakib5561` |
| code_hash | absent |
| seller.session | present (auth available) |

The seller signs in offline (two-step with the operator's phone — the code lands
on the phone and is typed in by the operator; the backend never reads it).

---

## 5. Selling configuration (`settings/config.json` — `selling_*` keys)

| Key | Value | Meaning |
|-----|-------|---------|
| `selling_buyers` | TGLionAPI, TG Get2, STTAR | Buyer profiles (name, bot handle, `sell_command`, `ledger` file). |
| `selling_bot` | `@TGLionAPI_bot` | Default/active buyer. |
| `selling_batch_limit` | `1` | Legacy batch cap (the GUI now sells the whole offerable selection via `sell_all`). |
| `selling_dry_run` | `false` | Dry-run default. |
| `selling_code_attempts` | `3` | OTP read attempts per account. |
| `selling_code_wait_seconds` | `40` | Seconds waited per attempt. |
| `selling_signout_already_sold` | `true` | Sign out even when the buyer says it already held the number (`duplicate`). |
| `selling_seller_phone` | `+8801611345818` | The seller account phone. |
| `selling_sold_since` | `2026-08-23` | Sales cut-off used by the Sold view. |

---

## 6. Sidecar data-quality notes

- **Non-ISO `reg_country` values exist**: e.g. numeric `117`, `107`, `70`,
  `78` appear as `reg_country` for some accounts (provider-written numeric ids).
  `selling.country_of()` deliberately falls back to the dialling code when the
  sidecar value is not a two-letter ISO code, and returns `""` for
  ambiguous/cannot-tell cases (e.g. NANP `+1`). This is handled in code, but it
  means a few accounts have no reliable country on the sell matrix.
- **A `?` country and a `?` reg_outcome** appear in `active` — one sidecar carries
  neither a valid country nor a known outcome. Worth a human look.
- **15 orphan sidecars** in `2fa` (sidecar, no session) — likely leftovers from
  failed clear-2FA / sign-out attempts. Not harmful (the accounts table lists by
  pair) but they are dead weight.
- **`status` vocabulary is tri-lingual in one folder** (`Alive`/`Free`/`Dead`/
  `2FA`), which the UI maps onto tiles. Keep an eye out for `Free` accounts that
  should really be `2FA` (7 such in `2fa`).
