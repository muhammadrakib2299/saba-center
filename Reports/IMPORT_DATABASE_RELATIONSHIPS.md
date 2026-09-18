# Import — Database Relationships & ER Diagram

Companion to `IMPORT_ACCOUNTS_FULL_WORKFLOW_AUDIT.md`. Entities and relationships are taken from `app/server/infra/models.py` and confirmed against the live schema (`sqlite_master`).

---

## 1. Tables involved in Import Accounts

| Table | Model | PK | Key FKs | Purpose |
|---|---|---|---|---|
| `imports` | `ImportRun` (`models.py:146`) | `id` | — | One import run; provenance + counts. |
| `import_items` | `ImportItem` (`models.py:193`) | `id` | `import_id → imports.id` (CASCADE) | One line per artefact and its outcome. |
| `quarantine_items` | `QuarantineItem` (`models.py:209`) | `id` | `import_id → imports.id` (SET NULL) | Broken files kept visibly, resolvable. |
| `accounts` | `Account` (`models.py:289`) | `id` | `import_id → imports.id` (SET NULL); `proxy_id → proxies.id` (SET NULL) | Inventory; state authority. |
| `account_events` | `AccountEvent` (`models.py:514`) | `id` | `account_id → accounts.id` (CASCADE) | Append-only per-account history. |
| `proxies` | `Proxy` (`models.py:234`) | `id` | — | Deduplicated SOCKS5 exits. |
| `tasks` | `Task` (`models.py:107`) | `id` | `account_id` (plain int, no FK) | Durable leased queue; per-account lease guard. |
| `audit_events` | `AuditEvent` (`models.py:90`) | `id` | — | Append-only audit. |
| `conversation_scans` | `ConversationScan` (`models.py:1178`) | `id` | `account_id`/`seller_account_id` (CASCADE) | Post-verify chat classification. |
| `offers` | `Offer` (`models.py:698`) | `id` | `account_id → accounts.id` (SET NULL); `run_id`; `buyer_id` | Sale attempts (participate downstream). |
| `sales` | `Sale` (`models.py:790`) | `id` | `offer_id` (SET NULL); `buyer_id` | Append-only money; denormalised phone/country. |

---

## 2. Keys & important indexes (from `models.py`)

- `accounts.phone` — **UNIQUE**, indexed (`models.py:295`). Basis of duplicate detection across live + soft-deleted rows.
- `accounts` composite indexes: `(availability, country_iso)`, `(availability, last_verified_at)` (`models.py:508-511`); `disposition` indexed (`models.py:479`); `waiting_until` indexed (`models.py:459`); `last_verified_at` indexed.
- `tasks.idempotency_key` — **UNIQUE** (`models.py:123`); `tasks.account_id` — plain int, per-account exclusivity guard (`models.py:124`); `state`, `next_run_at`, `lease_until`, `kind` indexed.
- `quarantine_items` index `ix_quarantine_open (reason, resolved_at)` (`models.py:231`).
- `import_items.import_id`, `.phone` indexed.
- `proxies` UNIQUE `(kind, host, port, username, credential_fingerprint)` (`models.py:278`).
- `sales` UNIQUE `(buyer_id, account_phone)` (`models.py:795`); `offers.offer_id` unique on `sales`.

---

## 3. State / status fields on `accounts`

| Column | Type / enum | Role |
|---|---|---|
| `liveness` | `Liveness` (unknown/alive/dead/banned) | does the credential work |
| `availability` | `Availability` (unverified/sellable/held/locked_2fa/offered/sold/quarantined) | may we sell it |
| `disposition` | `AccountDisposition` (frozen/banned/dead/deleted/waiting/duplicate/NULL) | why set aside (only while quarantined) |
| `twofa_present` | bool | a cloud password exists (Telegram-authoritative) |
| `twofa_password_enc` | blob | the password, if we hold it |
| `twofa_wall` | bool | saved at the wall, never signed in (file-only) |
| `waiting_until` / `waiting_kind` | datetime / str | when a Waiting fate ends and what it waits for (`sessions`/`twofa_reset`/NULL) |
| `verify_result` | str | last dial verdict (alive/dead/banned/unreachable/needs_2fa) |
| `unreachable_since/attempts/last_at` | datetime/int | the unreachable streak |
| `country_iso` / `country_source` | str / enum | routing country + provenance |
| `import_id` / `proxy_id` | FK | provenance / exit |
| `sold_offer_id` | int | which offer sold it |
| `lease_owner` / `lease_until` | str / datetime | one-client-per-account guard |

---

## 4. ER diagram (Mermaid — from the actual schema)

```mermaid
erDiagram
    IMPORTS ||--o{ IMPORT_ITEMS : "has line per artefact"
    IMPORTS ||--o{ ACCOUNTS : "sourced (SET NULL)"
    IMPORTS ||--o{ QUARANTINE_ITEMS : "held broken files (SET NULL)"
    PROXIES ||--o{ ACCOUNTS : "dialed through (SET NULL)"
    ACCOUNTS ||--o{ ACCOUNT_EVENTS : "history (CASCADE)"
    ACCOUNTS ||--o{ CONVERSATION_SCANS : "classified (CASCADE)"
    ACCOUNTS ||--o{ OFFERS : "offered (SET NULL, by id)"
    ACCOUNTS ||..o{ TASKS : "queued (account_id, no FK)"
    ACCOUNTS ||..o{ SALES : "sold (by account_phone)"
    BUYERS ||--o{ OFFERS : "to"
    OFFERS ||--o| SALES : "produced (SET NULL)"
    SELL_RUNS ||--o{ OFFERS : "batched (SET NULL)"

    IMPORTS {
        int id PK
        text source_path
        datetime started_at
        datetime finished_at
        int found_pairs
        int imported
        int duplicates_skipped
        int quarantined
        bool verify_after
        bool check_proxies
        text error
    }
    IMPORT_ITEMS {
        int id PK
        int import_id FK
        string phone
        enum outcome "imported|duplicate|quarantined|resolved"
        text detail
        string country_iso
    }
    QUARANTINE_ITEMS {
        int id PK
        int import_id FK "SET NULL"
        enum reason
        string phone
        text stored_path
        datetime resolved_at
        int resolved_by_import_id
    }
    ACCOUNTS {
        int id PK
        string phone UK
        int import_id FK "SET NULL"
        int proxy_id FK "SET NULL"
        enum liveness
        enum availability
        enum disposition "NULL unless quarantined"
        bool twofa_present
        blob twofa_password_enc
        bool twofa_wall
        datetime waiting_until
        string waiting_kind
        string verify_result
        datetime last_verified_at
        int sold_offer_id
        text notes
    }
    ACCOUNT_EVENTS {
        int id PK
        int account_id FK
        enum kind
        string from_state
        string to_state
        string actor
        json detail
    }
    PROXIES {
        int id PK
        string host
        int port
        string health
        datetime retired_at
    }
    TASKS {
        int id PK
        string kind
        json payload
        enum state
        int attempts
        int account_id "no FK"
        string idempotency_key UK
        json result
    }
    OFFERS {
        int id PK
        int account_id FK "SET NULL"
        string account_phone
        int buyer_id FK
        enum state
        enum verdict
        enum stage
    }
    SALES {
        int id PK
        int offer_id FK "SET NULL, UNIQUE"
        int buyer_id FK
        string account_phone
        int price_cents
        datetime verified_at
        datetime blocked_at
    }
```

Relationship cardinalities and delete rules are exactly as declared in `models.py` (`ForeignKey(..., ondelete=...)`). `tasks.account_id` and `sales/offers.account_phone` are deliberately **not** FKs so that ledger and queue rows survive an account row being purged (**B12/B17/B19**, `models.py:711,124`).

*No relationship in this diagram is invented; each maps to a `ForeignKey`/`relationship`/index in the model file, or (for the dotted lines) to a documented by-value join.*
