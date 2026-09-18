# Import — Workflow Diagrams & Demo Examples

Companion to `IMPORT_ACCOUNTS_FULL_WORKFLOW_AUDIT.md`.

---

## 1. Full import workflow (flow)

```mermaid
flowchart TD
    UI[Imports page · ImportWizard] -->|Pre-scan folder| PREV[POST /imports/preview\nimporting.preview - no copy]
    PREV --> REVIEW[Review: counts + 2FA callouts + per-pair table]
    UI -->|Import| API[POST /imports\nstart_import]
    REVIEW -->|Import N new| API
    API -->|validate path + vault| ENQ[enqueue import_path]
    ENQ --> WORK[worker._import_path]
    WORK --> RUN[Importer.run: scan + per-pair]
    RUN --> PP{per pair}
    PP -->|legacy marker| Q1[quarantine LEGACY]
    PP -->|not a phone / bad file| Q2[quarantine BAD_*]
    PP -->|half pair| Q3[quarantine ORPHAN or auto-resolve]
    PP -->|duplicate| DUP[ImportItem duplicate - no row]
    PP -->|good pair| ACC[create Account unverified\n+ ImportItem + AccountEvent]
    ACC --> SCHED[schedule_scan: verify_account x N + check_proxies]
    SCHED --> VER[verify_account: dial Telegram]
    VER --> WHO{whoami}
    WHO -->|alive, no gap| SELL[availability=sellable]
    WHO -->|alive + cloud_password_gap| L2FA[availability=locked_2fa\nfound_at_verification -> queue reset]
    WHO -->|dead / wall| DEAD[refuse_account\nquarantined+dead]
    WHO -->|banned| BAN[refuse_account\nquarantined+banned]
    WHO -->|unreachable| UNR[no demote\nreproxy_and_verify 1x]
    L2FA --> RST[reset_cloud_password]
    RST -->|ok| SELL
    RST -->|wait/retry| WAIT[quarantined+waiting+twofa_reset\nwaiting_until]
    WAIT -->|day up: possession.sweep| RST
    SELL --> INV[Inventory ▸ Sellable]
    L2FA --> INV2[Inventory ▸ 2FA Waiting]
    WAIT --> INV2
    DEAD --> INV3[Inventory ▸ Dead]
    BAN --> INV4[Inventory ▸ Banned]
    UNR --> INV5[stays in pool · Fresh exit N]
    INV --> REFRESH[UI refresh: /accounts + /imports/{id}/scan]
```

Major branches: **Normal/Sellable · 2FA Recoverable · Password Wall (→Dead) · Duplicate · Dead/Refused · Set Aside · Error/Retry.**

---

## 2. Verify sequence (recoverable 2FA)

```mermaid
sequenceDiagram
    participant W as worker (verify lane)
    participant V as verification.verify_account
    participant TG as Telegram (Telethon/SOCKS5)
    participant DB as accounts / tasks
    W->>V: verify_account(phone)
    V->>DB: acquire lease, build credential
    V->>TG: account_session() connect
    V->>TG: whoami()
    TG-->>V: ALIVE
    V->>TG: has_cloud_password()
    TG-->>V: True
    V->>DB: twofa_present := True (Telegram authoritative)
    V->>V: SELLABLE + cloud_password_gap -> LOCKED_2FA
    V->>DB: record_verification(locked_2fa) + AccountEvent
    V->>DB: found_at_verification -> note + enqueue reset_cloud_password
    Note over DB: account now in 2FA Waiting
```

---

## 3. Demo Examples (each with DB changes + UI destination)

### Example 1 — Normal account
`+66951701725` (import #17, real).
- Import → `accounts` row `unverified`, `twofa_present=0`, `twofa_wall=0`.
- Verify → `whoami=ALIVE`, `has_cloud_password=False` → `availability=sellable`, `verify_result=alive`.
- **UI:** Inventory ▸ **Sellable**. (Later sold → Sold.)
- DB: `accounts`(sellable), `account_events`(verified), `conversation_scans`.

### Example 2 — Recoverable 2FA
Signed-in session, Telegram confirms a cloud password we don't hold (e.g. the 12 live `waiting·twofa_reset` rows from imports #3/#5/#6).
- Import → `unverified`, `twofa_present=1` (from `twofa_protected`), `twofa_wall=0`, `twofa_password_enc=NULL`.
- Verify → `ALIVE` + `has_cloud_password=True` → `cloud_password_gap=True` → `LOCKED_2FA`.
- `found_at_verification` → note + `reset_cloud_password` queued.
- Reset → Telegram `wait` → `park` → `quarantined·waiting·twofa_reset`, `waiting_until=+7d`.
- Day up → `possession.sweep` re-queues reset → `ok` → `sellable`, re-verify.
- **UI:** Inventory ▸ **2FA Waiting** (with a countdown in the Ready cell), then **Sellable**.
- DB: `accounts`(locked_2fa→waiting→sellable), `tasks`(reset_cloud_password), `account_events`.

### Example 3 — Password wall (your import #17)
`+4915122687436` / `+66637712806` (real).
- Sidecar: `status=2FA`, `twoFA=""`, `twofa_state=session_dead`/`wall_only`.
- Import → `unverified`, `twofa_wall=1`, `twofa_present=0`, note `WALL_NOTE`.
- Verify → `is_user_authorized()=False` → `DEAD "Telegram holds no authorisation"` → `refuse_account` → `quarantined·dead`, `twofa_wall=1`.
- **No reset queued** (guarded). **Not recoverable.**
- **UI:** Inventory ▸ **Dead**; History `refused` + `twofa_wall`; pre-scan had warned.
- DB: `accounts`(quarantined·dead), `account_events`(verified→quarantined, quarantined), `audit_events`(account.rejected). Pair kept in vault.

### Example 4 — Duplicate
Any of the 23 `2FA - one 19-09-26` numbers already in inventory.
- Import → `_process` duplicate branch (`select Account where phone`) → `ImportItem(duplicate, "already in inventory")`, **no row created**.
- **UI:** History `duplicates` count; the existing row keeps its current tab (here, Dead).

### Example 5 — Failed / dead account (Telegram rejects)
A revoked session.
- Import → `unverified`.
- Verify → `AuthKeyUnregisteredError` → `DEAD "auth key is not registered"` → `refuse_account` → `quarantined·dead`.
- **UI:** Inventory ▸ **Dead**, Telegram's sentence on the row. Re-importable (duplicate); a later verify that finds it alive clears the fate (D69).

---

## 4. Import #17 as it actually happened (real data)

```mermaid
flowchart LR
    F["folder: 2FA - one 19-09-26\n27 pairs"] --> S{scan + per pair}
    S -->|23 already in inventory| D["duplicate\n(all already Dead·wall from import #13)"]
    S -->|3 new wall sessions| W["twofa_wall=1 → verify DEAD → Dead tab"]
    S -->|1 Free signed-in| A["alive → sellable → SOLD"]
    W --> R["0 to 2FA Waiting · 0 resets"]
    D --> R
```

Outcome: **0 accounts to 2FA Waiting, 0 resets** — correct, because the folder held no recoverable-2FA numbers. The recoverable path is proven working elsewhere (12 live `waiting·twofa_reset` rows).
