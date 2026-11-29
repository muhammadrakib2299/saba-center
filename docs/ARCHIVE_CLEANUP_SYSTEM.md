# Architecture & Design: Permanent Account Archive Database & Automated 7-Day Cleanup System

**Project:** `TG_Sell_Automation`  
**Phase:** Phase A (Read-Only Audit) & Phase B (System Design & Migration Plan)  
**Author:** Antigravity AI  
**Date:** October 11, 2026  
**Status:** Design Proposal & Audit Complete (Awaiting User Review Before Implementation)

> **Implemented** the same day (SESSION.md §282, migration `a8e4c1f92b70`): the tables are
> `account_archives`, `archive_files`, `cleanup_jobs` and `cleanup_logs` (`docs/DATABASE.md`
> §3.29–3.32), the routes are `GET /archive/{phone}`, `POST /archive/{phone}/restore`,
> `POST /cleanup/run`, `GET /cleanup/jobs` and `GET /cleanup/jobs/{id}/logs` (`docs/API.md`,
> *Operations*), and the **weekly** (7-day, `jobs.py:139`) `cleanup_sold_accounts` job runs it. The counts in Phase A are a
> 2026-10-11 snapshot. One defect in the first implementation — the cleanup could delete a sold
> account the archive had never preserved while the vault was locked — is `bugs.md` §14, fixed.
> Since 2026-11-02 the job also removes a sold account's Account Lab portable profile. This file is
> kept as the design record; the code is the authority.

---

## Executive Summary

This document provides a comprehensive **read-only audit** of the current account storage, database schema, selling pipeline, payment confirmation workflow, and retention logic in `TG_Sell_Automation`. It introduces the formal design for:

1. **A Permanent Account Archive Database:** A permanent, normalized historical data store that preserves the complete lifecycle, metadata, import batches, diagnostics, selling events, buyer/payment details, and cryptographically verified file records for every account—permanently queryable even after its on-disk folder in `data/vault/accounts/` is removed.
2. **An Automated 7-Day Cleanup System:** An idempotent, schedule-driven cleanup engine that targets **only** accounts whose sale has been completed **and** whose payment has been authoritatively confirmed as received for at least 7 days, with mandatory pre-deletion archival verification, dry-run safety, and auditable decision logs.

---

## Phase A: Read-Only System Audit

### 1. Database Engine, Schema & Integrity
* **Database File:** `data/app.db` (SQLite in WAL mode). Checked via read-only URI mode (`file:data/app.db?mode=ro`).
* **Integrity:** `PRAGMA integrity_check` returned `ok`. Foreign keys are fully compliant.
* **Alembic Migration State:**
  * Single linear migration head at revision `e7a3c9f15b20` (`proxies.saved_at`).
  * 32 active relational tables in SQLite.
  * System uses programmatic migrations via `app.server.schema.ensure_schema()`, executed automatically on startup.
* **Current Account & Sales Population:**
  * **Accounts in DB (`accounts` table):** Exactly **1,574** total rows (`deleted_at IS NULL` on all).
  * **Availability Breakdown:**
    * `quarantined`: 1,259 accounts (1,243 `disposition = dead`, 16 `disposition = frozen`).
    * `locked_2fa`: 213 accounts (cloud-password wall accounts).
    * `sold`: 102 accounts (accounts that transitioned through settlement or manual sales to sold).
    * `sellable`, `unverified`, `held`, `offered`: 0 accounts currently.
  * **Sales Records in DB (`sales` table):** Exactly **1,049** total records:
    * `verified_at IS NOT NULL` (Payment confirmed received): **1,028** sales.
    * `rejected_at IS NOT NULL` (Buyer refused / spam refusal / refunded): **17** sales.
    * `blocked_at IS NOT NULL` (Awaiting sign-out / 24h wait): **0** sales.
    * `verified_at IS NULL` (Pending payment receipt): **4** sales.

---

### 2. On-Disk Account Storage (`data/vault/accounts/`)
* **Storage Path:** `data/vault/accounts/<phone>/`
* **Current Physical Directories:** Exactly **1,381** folders present on disk.
* **Mapping Analysis to Database Rows:**
  * **1,381 out of 1,381** vault folders (100%) match an existing `Account` record in `app.db`.
  * **0** vault folders are orphaned or untracked.
  * **193** accounts in `accounts` table do NOT have a folder on disk: All 193 are legacy quarantined accounts marked `availability = 'quarantined'`, `disposition = 'dead'` whose directories were cleared or quarantined in earlier operations.
* **Folder Contents Across the 1,381 Vault Folders:**
  * `sidecar.json`: Present in **1,381** folders (original registrator metadata, verbatim JSON).
  * `credential.enc`: Present in **1,381** folders (AES-256-GCM sealed `{dc_id, auth_key, api_id, api_hash}`).
  * `account.session`: Present in **1,334** folders (live or revoked SQLite Telethon session).
  * `sold/` subfolder: Present in **54** folders.
  * `sold/account.session`: Present in **48** folders (pre-logout snapshot taken during settlement).
  * `sold/manifest.json`: Present in **54** folders (SHA-256 manifest from settlement).

---

### 3. Authoritative Source of Truth for Statuses & Payment Confirmation

| Field / Concept | Authoritative DB Column / Table | Source Logic | Rules & Gotchas |
| :--- | :--- | :--- | :--- |
| **Account Identity** | `accounts.phone` (Natural Key), `accounts.telegram_user_id` | Import sidecar parsing | `phone` is E.164 without `+`. |
| **Country** | `accounts.country_iso`, `accounts.dial_code` | `phones.resolve_country()` | Resolved from phone digits, not sidecar's `reg_country`. |
| **Account Lifecycle** | `accounts.availability` (`Availability` enum) | State transitions | `sellable`, `locked_2fa`, `sold`, `quarantined`. |
| **Lifecycle History** | `account_events` table (`AccountEvent`) | Append-only ledger | Records every status change with actor, timestamp, and details. |
| **Import Provenance** | `imports` (`ImportRun`), `import_items` (`ImportItem`) | `services/importing.py` | Tracks source path, timestamp, counts, per-phone outcome. |
| **Selling Attempt** | `offers` table (`Offer`) | `services/selling.py` | Tracks attempt number, dialogue stage, verdict, prices. |
| **Sale Record** | `sales` table (`Sale`) | `services/settlement.py` & `manual_sales.py` | One number, one sale per buyer (`uq_sales_buyer_account_phone`). |
| **Payment Confirmation** | `Sale.verified_at` | `services/reconciliation.py` | **CRITICAL:** A sale is NOT confirmed paid just because `sold_at` exists! It requires `verified_at IS NOT NULL` and `rejected_at IS NULL` and `blocked_at IS NULL`. |
| **Buyer Identity** | `buyers` table (`Buyer.id`, `Buyer.key`) | DB configuration | e.g. `tglion`, `tg_get2`, `newone`, `botstar`. |
| **Price Adjustments** | `sale_adjustments` table (`SaleAdjustment`) | `reconciliation.py` | Tracks differences between quoted price and credited price. |

#### Detailed Audit of the 102 Accounts Marked `availability = 'sold'`
Joining `accounts` where `availability = 'sold'` with `sales`:
* **94 accounts:** Confirmed paid (`verified_at IS NOT NULL`, `rejected_at IS NULL`, `blocked_at IS NULL`) and the confirmation timestamp is **>= 7 days old**.
* **8 accounts:** Unverified payment (`verified_at IS NULL`)! Sold via `NewOne` or hand-sale without subsequent credit confirmation.
* **4 accounts:** Refused/rejected (`rejected_at IS NOT NULL`)!
> [!IMPORTANT]
> This proves why checking `verified_at IS NOT NULL` and `rejected_at IS NULL` is mandatory. Indiscriminate deletion based solely on `availability = 'sold'` would have prematurely deleted folders for 8 unconfirmed and 4 rejected sales!

---

### 4. Deficiencies in Current Cleanup / Retention Logic
Inspecting `app/server/services/retention.py` (`purge_due()`):
1. **No Payment Verification:** Existing `purge_due()` checks only `Sale.sold_at < cutoff`. It completely ignores `verified_at`, risking deletion/shredding of unconfirmed or disputed sales.
2. **Incomplete Directory Cleanup:** It only shreds `sold/account.session` and active `account.session`. The account directory `data/vault/accounts/<phone>` remains on disk forever with `sidecar.json`, `credential.enc`, and `sold/manifest.json`.
3. **No Permanent Historical Archive Table:** When files are eventually unlinked or modified, there is no normalized database archive table preserving raw sidecar attributes, checksum records, or encrypted session backups. Future research on batch provenance or recovery is hindered.
4. **No Dry-Run or Eligibility Reporting:** The operator cannot preview which accounts will be cleaned up.

---

## Phase B: Architecture & Design Proposal

### 1. Permanent Account Archive Database Schema

To ensure that historical research data survives folder deletion permanently, we introduce four normalized tables via an Alembic migration:

```mermaid
erDiagram
    ACCOUNTS ||--o| ACCOUNT_ARCHIVES : "archived into"
    ACCOUNT_ARCHIVES ||--o{ ARCHIVE_FILES : "contains preserved files"
    CLEANUP_JOBS ||--o{ CLEANUP_LOGS : "records decisions in"
    ACCOUNT_ARCHIVES ||--o{ CLEANUP_LOGS : "audited by"
    SALES ||--|| ACCOUNT_ARCHIVES : "referenced by"

    ACCOUNT_ARCHIVES {
        int id PK
        string phone UK
        bigint telegram_user_id
        string country_iso
        string dial_code
        string first_name
        string last_name
        string username
        string reg_provider
        string reg_outcome
        datetime register_time
        json device_fingerprint
        json sidecar_metadata
        int cost_cents
        string currency
        int import_id FK
        string import_source_path
        datetime imported_at
        json import_history
        json lifecycle_history
        json diagnostics
        json sale_history
        int sale_id FK
        int buyer_id FK
        string buyer_name
        int price_cents
        datetime sold_at
        datetime payment_verified_at
        string cleanup_status
        datetime folder_cleaned_at
        string cleanup_job_id
        datetime created_at
        datetime updated_at
    }

    ARCHIVE_FILES {
        int id PK
        int archive_id FK
        string phone
        string filename
        int file_size_bytes
        string sha256_checksum
        boolean is_encrypted
        binary encrypted_payload
        datetime archived_at
    }

    CLEANUP_JOBS {
        int id PK
        string job_type
        boolean dry_run
        datetime started_at
        datetime finished_at
        int accounts_scanned
        int accounts_eligible
        int accounts_cleaned
        int accounts_skipped
        int accounts_failed
        bigint reclaimed_bytes
        text error_summary
    }

    CLEANUP_LOGS {
        int id PK
        int job_id FK
        string phone
        string decision
        text reason
        int sale_id
        datetime sold_at
        datetime payment_verified_at
        boolean archive_verified
        json files_removed
        datetime created_at
    }
```

#### Detailed Model Specifications

#### `AccountArchive` (`account_archives`)
* **Primary Key:** `id` (Integer).
* **Identity:**
  * `phone` (String(20), Unique, Indexed)
  * `telegram_user_id` (BigInteger, nullable, indexed)
  * `first_name`, `last_name`, `username` (Strings)
  * `country_iso` (String(2), indexed), `dial_code` (String(8)), `country_source` (String(20))
* **Original Registrator Metadata (from `sidecar.json`):**
  * `reg_provider` (String(80), nullable)
  * `reg_outcome` (String(32), nullable)
  * `register_time` (UtcDateTime, nullable)
  * `device_fingerprint` (JSON, dict containing device model, SDK, app version, language, system pack)
  * `sidecar_metadata` (JSON, sanitized full sidecar dictionary preserving all original fields)
* **Economics & Import Provenance:**
  * `cost_cents` (Integer, nullable)
  * `currency` (String(3), default "USD")
  * `import_id` (Integer, nullable, indexed)
  * `import_source_path` (Text, nullable)
  * `imported_at` (UtcDateTime)
  * `import_history` (JSON, array of all import attempts and outcomes for this phone)
* **Lifecycle & Diagnostics:**
  * `lifecycle_history` (JSON, compiled timeline of all `AccountEvent` entries: state transitions, actors, timestamps)
  * `diagnostics` (JSON, last verification result, chat counts, other_sessions data, unreachability streak, error notes)
* **Sale & Payment Financials:**
  * `sale_id` (Integer, nullable, indexed)
  * `buyer_id` (Integer, nullable, indexed)
  * `buyer_name` (String(120), nullable)
  * `price_cents` (Integer)
  * `quoted_price_cents` (Integer, nullable)
  * `price_source` (String(20))
  * `raw_price_line` (Text, nullable)
  * `sold_at` (UtcDateTime, indexed)
  * `payment_verified_at` (UtcDateTime, indexed)
  * `sale_adjustments_cents` (Integer, default 0)
  * `net_proceeds_cents` (Integer)
  * `offers_summary` (JSON, array of all historical sale attempts, buyers, quotes, and transcript receipts)
* **Cleanup Status & Audit:**
  * `cleanup_status` (String(24), indexed: `retained`, `eligible`, `archived`, `folder_deleted`, `failed`)
  * `folder_cleaned_at` (UtcDateTime, nullable)
  * `cleanup_job_id` (String(64), nullable)
  * `created_at`, `updated_at` (UtcDateTime)

#### `ArchiveFile` (`archive_files`)
* **Primary Key:** `id` (Integer).
* **Foreign Key:** `archive_id` (ForeignKey(`account_archives.id`, ondelete="CASCADE"), indexed).
* **Identity:** `phone` (String(20), indexed).
* **File Details:**
  * `filename` (String(80): `account.session`, `sidecar.json`, `credential.enc`, `photo.jpg`, `manifest.json`).
  * `file_size_bytes` (Integer).
  * `sha256_checksum` (String(64), cryptographic hash taken before deletion).
  * `is_encrypted` (Boolean, default True).
  * `encrypted_payload` (LargeBinary, nullable): AES-256-GCM sealed blob of the file contents using the vault data key (`secret_box.encrypt`).
  * `archived_at` (UtcDateTime).

#### `CleanupJob` (`cleanup_jobs`)
* Records every execution of the cleanup scheduler or manual cleanup command.
* Fields: `id`, `job_type` (`scheduled_7day`, `manual_dry_run`, `manual_execute`), `dry_run` (Boolean), `started_at`, `finished_at`, `accounts_scanned`, `accounts_eligible`, `accounts_cleaned`, `accounts_skipped`, `accounts_failed`, `reclaimed_bytes`, `error_summary`.

#### `CleanupLog` (`cleanup_logs`)
* Detailed item-level audit log recording the decision for each evaluated account.
* Fields: `id`, `job_id` (FK), `phone`, `decision` (`deleted`, `skipped_unpaid`, `skipped_rejected`, `skipped_recent`, `skipped_archive_error`, `dry_run_eligible`), `reason` (Text), `sale_id`, `sold_at`, `verified_at`, `archive_verified` (Boolean), `files_removed` (JSON), `created_at`.

---

### 2. Precise Cleanup Eligibility Policy & 7-Day Schedule

The cleanup job will run automatically every **7 days** (registered via `app.server.jobs.Job` with `every=timedelta(days=7)` and configurable in Site Settings).

An account folder in `data/vault/accounts/<phone>` is eligible for deletion **IF AND ONLY IF** all 7 conditions hold:

```
[Account in accounts table]
          │
          ▼
1. Is availability == 'sold'? ──────────────► NO  ──► [SKIP: Not sold]
          │ YES
          ▼
2. Authoritative Sale exists? ──────────────► NO  ──► [SKIP: No sale row]
          │ YES
          ▼
3. Payment verified received? ──────────────► NO  ──► [SKIP: Payment unverified (Sale.verified_at IS NULL)]
   (verified_at IS NOT NULL)
          │ YES
          ▼
4. Free of rejects / blocks?  ──────────────► NO  ──► [SKIP: Sale rejected or blocked (rejected_at / blocked_at set)]
   (rejected_at IS NULL AND blocked_at IS NULL)
          │ YES
          ▼
5. Age >= 7 days?             ──────────────► NO  ──► [SKIP: Under 7-day cooldown (now - verified_at < 7 days)]
   (verified_at <= now - 7 days AND sold_at <= now - 7 days)
          │ YES
          ▼
6. Full archive committed &   ──────────────► NO  ──► [SKIP: Archival failed or hash mismatch]
   hashes cryptographically verified?
          │ YES
          ▼
7. Decision audited in CleanupLog & AuditEvent?
          │ YES
          ▼
[SAFE TO DELETE: Unlink data/vault/accounts/<phone>]
```

#### Safe Handling of Edge Cases
1. **Missing or Corrupted Files:** If a folder is missing `sidecar.json` or files are unreadable, the error is logged in `CleanupLog` with `decision = "skipped_corrupted_file"`, and the folder is retained.
2. **Ambiguous or Shared Folders:** The deletion logic validates that the path is strictly `data/vault/accounts/<phone>` and resolves directly under `accounts_dir`. Path traversal (`..`) or symbolic links are refused.
3. **Database Locks & Crashes:** Archival write and hash verification are committed in SQLite before any file deletion occurs. If a crash occurs after archival write but before folder deletion, a subsequent run recognizes the archive is already valid and proceeds idempotently.
4. **Dry-Run Capability:** Built-in `dry_run=True` mode produces the exact list of eligible accounts, calculated reclaimed space, and skips, with zero file alterations.

---

### 3. Security, Encryption & Recovery Strategy

#### Research Data vs. Sensitive Secrets Separation
* **Research Data (Stored Unencrypted in Normalized Columns):**
  * Phone, Telegram user ID, registration timestamp, country ISO, device models, app version, SDK, dialogue counts, proxy host, import run ID, sales price, currency, buyer platform, timestamps.
  * *Rationale:* Enables fast SQL aggregations, date-range filtering, and cohort analysis without decryption overhead.
* **Sensitive Credentials (Encrypted via AES-256-GCM):**
  * `.session` file contents (SQLite Telethon auth key).
  * `credential.enc` and `twofa_password`.
  * *Rationale:* Protects account access tokens from disk leaks or unauthenticated database reads.

#### Cryptographic Preservation & Sealing
* Before an account folder is unlinked, each file (`sidecar.json`, `credential.enc`, `photo.jpg`, and `account.session` if present) is:
  1. Hashed with SHA-256.
  2. Sealed using `secret_box.encrypt(content, table="archive_files", column=filename, row=phone)`.
  3. Stored in `archive_files.encrypted_payload`.
  4. The record is committed and re-read; SHA-256 is verified against the original before deletion.

#### Recovery Workflow (`tgsell archive restore <phone>`)
If an operator ever needs to reconstitute the physical account folder from the archive database:
1. Ensure vault is unlocked (`secret_box.unlocked`).
2. Query `account_archives` and `archive_files` for `<phone>`.
3. For each file in `archive_files`, decrypt `encrypted_payload` via `secret_box.decrypt()`.
4. Verify SHA-256 of decrypted payload against `archive_files.sha256_checksum`.
5. Atomically write to `data/vault/accounts/<phone>/<filename>`.
6. Account folder is restored to its exact original state.

---

### 4. Comprehensive Future Research Capabilities

Once the permanent archive is implemented, the application can answer all required historical research queries via standard SQL or API endpoints:

1. **Import Cohorts & Provenance:**
   ```sql
   SELECT date(imported_at) as import_day, country_iso, import_id, count(*) as total_accounts
   FROM account_archives
   GROUP BY import_day, country_iso, import_id;
   ```
2. **Sales & Revenue by Buyer / Country / Date:**
   ```sql
   SELECT buyer_name, country_iso, count(*) as accounts_sold, sum(price_cents) as gross_revenue_cents, sum(net_proceeds_cents) as net_cents
   FROM account_archives
   WHERE cleanup_status IN ('archived', 'folder_deleted')
   GROUP BY buyer_name, country_iso;
   ```
3. **Turnaround & Decay Time Analysis:**
   ```sql
   SELECT phone,
          (julianday(sold_at) - julianday(imported_at)) as days_to_sale,
          (julianday(payment_verified_at) - julianday(sold_at)) as days_to_payment,
          (julianday(folder_cleaned_at) - julianday(payment_verified_at)) as days_to_cleanup
   FROM account_archives
   WHERE folder_cleaned_at IS NOT NULL;
   ```
4. **Cleanup Audit Trail:**
   ```sql
   SELECT cl.phone, cl.decision, cl.reason, cl.verified_at, cj.started_at
   FROM cleanup_logs cl
   JOIN cleanup_jobs cj ON cl.job_id = cj.id
   ORDER BY cl.created_at DESC;
   ```

---

## Phase C & D Implementation & Verification Roadmap

### Implementation Plan
1. **Database Migration (`Alembic`):**
   * Create revision `xxxx_account_archive_and_cleanup_tables.py` adding `account_archives`, `archive_files`, `cleanup_jobs`, `cleanup_logs`.
2. **Domain & ORM Models (`app/server/infra/models.py`):**
   * Implement `AccountArchive`, `ArchiveFile`, `CleanupJob`, `CleanupLog` models with typed relations and indexes.
3. **Archival Service (`app/server/services/archive.py`):**
   * Implement `archive_account(session, phone)`: Compiles complete history, hashes files, encrypts payloads, and verifies database persistence.
   * Implement `restore_account(session, phone)`: Reconstitutes original vault directory from archive.
4. **Cleanup Service (`app/server/services/cleanup.py`):**
   * Implement `run_cleanup_job(dry_run=False)`:
     - Evaluates eligibility (Sold + Verified Paid >= 7 Days + Unrejected).
     - Performs pre-deletion archival and verification.
     - Unlinks account folder in `data/vault/accounts/<phone>`.
     - Logs decision to `cleanup_logs` and `audit_events`.
5. **Scheduled Job Integration (`app/server/jobs.py` & `worker.py`):**
   * Register `Job(kind="cleanup_sold_accounts", every=timedelta(days=7), needs_vault=True)`.
   * Add worker handler `@handler("cleanup_sold_accounts")`.
6. **API Routes & CLI:**
   * `GET /api/v1/cleanup/status` (next due run, stats)
   * `POST /api/v1/cleanup/run` (manual trigger with `dry_run` option)
   * `GET /api/v1/archive/{phone}` (view full archive record)
7. **Automated Unit & Integration Tests:**
   * Test unpaid sales skipped (`verified_at IS NULL`).
   * Test rejected sales skipped (`rejected_at IS NOT NULL`).
   * Test sales < 7 days old skipped.
   * Test verified sales >= 7 days archived, verified, and cleaned.
   * Test corrupted/missing files handled safely.
   * Test dry-run accuracy.
   * Test restore functionality and SHA-256 roundtrip.

---

## Acceptance Criteria
- [x] Read-only audit of database schema, storage paths, and payment records completed and documented.
- [x] Authoritative payment confirmation rule established (`Sale.verified_at IS NOT NULL`, `rejected_at IS NULL`, `blocked_at IS NULL`).
- [x] Normalized archive schema designed with full research data preservation and encrypted file recovery.
- [x] Precise 7-day cleanup policy specified with zero risk to unpaid, pending, or active accounts.
- [ ] Alembic migration and models implemented.
- [ ] Archive service with SHA-256 verification and AES-256-GCM encryption implemented.
- [ ] Cleanup service with dry-run support implemented.
- [ ] 7-day recurring job registered in `jobs.py` and `worker.py`.
- [ ] 100% automated test coverage across all edge cases (unpaid, rejected, corrupted, clean).
