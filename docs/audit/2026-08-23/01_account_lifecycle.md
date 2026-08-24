> **Frozen audit document.** Point-in-time audit of the predecessor system (SABA MoBeLa V0.1) taken 2026-08-23. Numbers and code references describe that system, not the app being built here. Kept verbatim as evidence — do not update. See [../README.md](../README.md) and [/docs/ANALYSIS.md](../../ANALYSIS.md).

# Audit Report 01 — The Account Lifecycle (Registration → Staging → Active → Sold)

## 1. Purpose

This document traces exactly how one Telegram account is created, and from that
moment how its two files — the `.session` and the `.json` sidecar — are built,
stored, promoted, and eventually archived after a sale.

## 2. The two files that make an "account"

| File | Format | Role |
|------|--------|------|
| `<phone>.session` | Telethon SQLite database | Holds the **auth key(s)** — the actual Telegram login credential. Deleting it (via `log_out()`) logs the account out for good. |
| `<phone>.json` | JSON (sidecar) | Holds **metadata**: phone, `user_id`, name/username, the full **device fingerprint** (api_id/api_hash, app_version, device, sdk, lang codes, tz_offset, etc.), 2FA password, `register_time`, `status`, `reg_country`, `reg_operator`, `reg_outcome`, the **redacted proxy exit**, and `reg_provider` / `reg_activation_id`. |

The two are always written and moved **as a pair**. An orphaned file (one without
the other) is not an account — it is a staging artefact or a broken state.

## 3. Storage model (`sessions/`)

```
sessions/
├── _building/     # STAGING. In-flight registrations live here before being proved.
├── active/        # FINISHED, proof-checked, sellable. This is the sell pipeline's input.
├── 2fa/           # Finished but behind a cloud password — needs the 2FA cleared to sell.
├── keep/          # Withheld / not-for-release accounts (status "Free", 34 pairs).
├── Sold/          # Archive copy of accounts that were actually sold.
├── deleted/       # (Empty on this install — reserved.)
└── Privious_AC/   # Historical archive with nested 2fa/ and active/ subfolders (451 pairs).
```

> The `active`/`2fa`/`Sold` folders are the product inventory. `_building` is
> deliberately **outside** the accounts-table folders so a staging pair cannot
> masquerade as a finished account.

## 4. The registration pipeline (`src/local/registrator.py` → `_register_one`)

Working bottom-up from the code (the flow is `_handle_registrator` → `_register_one`):

1. **Rent a number + claim the slot.** A number row from the imported list is
   leased (an in-flight claim prevents two worker slots from touching the same
   staging file), and a session is created in `sessions/_building/`.

2. **Dial Telegram as a real device.** Telethon connects using a **device
   fingerprint** (api_id/api_hash, device model, sdk, lang/language packages,
   tz_offset, perf category) so the new account "looks like" a genuine Android
   install. A proxy exit is consumed/proxied at dial time.

3. **Ask for the code + solve the captcha.** The SMS/phone code and sign-in go
   through the activation API (`reg_provider`, `reg_activation_id`). A captcha
   may be solved; its cost is charged to the account.

4. **Register or adopt.** The final step is either a fresh registration or an
   adoption of a number that already had an account. The result is stamped into
   the sidecar as `reg_outcome` (`registered` / `adopted` / `2fa` / `2fa_workable`).

5. **Build the sidecar.** A `meta` dict is constructed (see section 6) including
   phone, `session_file`, `user_id`, names, username, the **full device
   fingerprint**, 2FA, timestamps, `status: "Free"`, `module: "Registrator"`,
   `program: "SABA MoBeLa V0.1"`, `reg_country`, `reg_operator`, `reg_service`,
   `reg_outcome`, `sessions_reset_due`, and a **redacted proxy** (the live exit
   password is replaced so the sidecar travels without leaking credentials).

6. **Write the sidecar in the staging folder** via `_write_meta()` /
   `_atomic_write_json()` — a temp file then rename, so a crash leaves a whole
   file, never a torn one. The sidecar is written *before* the rental is closed:
   from this moment the pair is a **recoverable account**, even if nothing else
   completes.

7. **Proof, not assumption — `_verify_login` (on by default).** The session is
   **reopened from the file just written** and asked who it is. Only a session
   that really signs in earns `sessions/active` and the DONE tile. A session that
   Telegram holds no authorisation for (`dead`) or that could not be reached
   (`unknown`) is **left in staging**, not counted, and not promoted.

8. **Promote to `sessions/active`.** `_promote_session()` moves the **whole pair**
   (`.session` + `.json`) from `_building/` to `sessions/active/`. If the move
   fails (locked file, antivirus, read-only folder), the move is **rolled back**
   so the pair is never split across folders, and the success line tells the
   truth ("could NOT be moved") instead of claiming a promotion that did not
   happen.

9. **2FA branch.** If sign-in was stopped by a cloud password, the pair is filed
   to `sessions/2fa/` instead, waiting for the two-step password to be supplied
   before it can be sold.

## 5. Status vocabulary on the sidecar

The `status` field is the per-account state shown in the accounts table:

| Status | Meaning |
|--------|---------|
| `Free` | Signed in, no pending block, sellable. |
| `Alive` | Proof-checked / healthy on the last check sweep. |
| `2FA` | Behind a cloud password — sellable only after the 2FA is cleared. |
| `Dead` | Telegram holds no authorisation for the file. |
| `Ban` / `ErrorConnection` | Blocked / unreachable (same vocabulary used by imported sessions). |

## 6. Sidecar schema (what a registered account's `.json` carries)

```jsonc
{
  "phone": "905376195445",          // no leading +
  "session_file": "905376195445",
  "user_id": 1234567890,
  "first_name": "...", "last_name": "...", "username": "...",
  "api_id": 000000,  "api_hash": "...",        // both spellings stored
  "app_id": 000000,  "app_hash": "...",
  "app_version": "10.x.x", "device": "Pixel 6 ...",
  "sdk": "34", "lang_code": "en", "system_lang_code": "en",
  "lang_pack": "android", "tz_offset": 10800, "perf_cat": "5",
  "twoFA": "",                            // cloud password if 2FA enabled
  "register_time": 1700000000,
  "last_check_time": 1700000000,
  "time": "HH:MM:SS(DD.MM.YY)",
  "status": "Free",
  "sex": "...", "work": 0, "avatar": "img/default.png", "ipv6": false,
  "module": "Registrator", "program": "SABA MoBeLa V0.1",
  "reg_country": "tr", "reg_operator": "any", "reg_service": "...",
  "reg_outcome": "registered",
  "sessions_reset_due": 0,
  "proxy": { "...": "redacted" },         // exit secret replaced
  "reg_provider": "...", "reg_activation_id": "..."
}
```

## 7. From active to sold — the hand-off to the selling engine

The accounts in `sessions/active` are the **input** to the selling workflow. The
seller communicates with a buying bot, offers each number, and on a confirmed
`"sold"` verdict:

1. The bot's confirmation and price are recorded in the **buyer's ledger**.
2. `sign_out_and_archive()` **copies** the whole account file set into
   `sessions/Sold/`, then **logs the account out** and erases the active copies.
3. Because `log_out()` deletes the `.session`, the archive copy in `Sold/` is
   what survives to document the sale.

The full selling loop is described in `03_selling_system.md`.

## 8. Key invariants observed in code

- A pair is **atomic**: written by temp+rename, moved whole, rolled back on any
  partial failure.
- Only a **proved-sign-in** session reaches `active`.
- The sidecar is written **before** the rental is closed, so no completed
  registration ever loses its recoverable record.
- `_building` is **not** a product folder — it is staging only, and invisible to
  the accounts table.
- The one thing that **destroys** an account is Sign out (`log_out()`); every
  other path keeps the files.
