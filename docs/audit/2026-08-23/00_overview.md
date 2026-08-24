> **Frozen audit document.** Point-in-time audit of the predecessor system (SABA MoBeLa V0.1) taken 2026-08-23. Numbers and code references describe that system, not the app being built here. Kept verbatim as evidence — do not update. See [../README.md](../README.md) and [/docs/ANALYSIS.md](../../ANALYSIS.md).

# SABA MoBeLa V0.1 — Audit Report (TGSell)

**Project audited:** `D:\Saba Mobela working`
**Audit report location:** `D:\Projects\TGSell`
**Audit date:** 2026-08-23 (server verified live on `http://127.0.0.1:7777`)

This audit examines, end to end, how Telegram accounts are registered, how their
`.session` + `.json` files are built and stored, and how the automatic selling
workflow moves inventory into the hands of buying bots via the seller account and
the per-buyer ledgers.

---

## Report index

| File | What it covers |
|------|----------------|
| `01_account_lifecycle.md` | The full account lifecycle: registration → staging → active → (2FA / keep) → sold → archived. Exactly how a `.session` and its `.json` sidecar are created and stored. |
| `02_data_audit.md` | Live inventory counts per folder, pair integrity (session↔json), orphan analysis, sidecar schema snapshot, and ledger tallies. |
| `03_selling_system.md` | The automatic selling engine: seller account, buyers, per-buyer ledgers, classification verdicts, the one-way sign-out door, archiving, and the GUI flow. |
| `04_findings_risks.md` | Findings, data-integrity observations, operational risks, and recommendations. |

## Executive summary

- **Technology:** Windows desktop app. Python 3.11 + Telethon take Telegram calls.
  UI is a local web app (`eel + bottle + gevent`) served on `127.0.0.1:7777`.
- **Inventory (live, 2026-08-23):** `sessions/active` holds **107** sellable
  session+json pairs (74 `Alive` + 32 `Free` + 1 adopted); `sessions/2fa` holds
  **113** pairs plus 15 orphan sidecars; `sessions/keep` holds **34** pairs;
  `sessions/Sold` holds **29** archived sold pairs; the historical archive
  `sessions/Privious_AC` holds **451** pairs in nested `2fa`/`active` folders.
  `sessions/_building` holds **11** orphaned staging `.session` files with no
  sidecar yet (in-flight/abandoned).
- **Sales recorded:** `sell_ledger.json` (TG Get2 buyer) = **90** offers,
  **62 sold**, ~**$39.72** earned (28.48 explicit `price_usd` + 11.24 parsed from
  the bot's `Price ( x.xx )` line). `sell_ledger.tglionapi.json` = **13** offers,
  **10 sold**, **$5.30**. `sell_ledger.sttar.json` does not exist yet
  (STTAR buyer configured but never used).
- **Safety design:** selling defaults to a **dry run** and a **batch limit of 1**;
  classification defaults unknown; the one-way door signs an account out only on
  `sold`/`duplicate`, and `log_out()` deletes the `.session`, so a misclassified
  reply costs the account, not a retry.
