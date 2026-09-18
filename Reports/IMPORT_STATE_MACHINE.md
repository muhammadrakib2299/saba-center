# Import — Account State Machine

Companion to `IMPORT_ACCOUNTS_FULL_WORKFLOW_AUDIT.md`. Only states that **actually exist** are used (`app/server/domain/states.py`). Every transition names its FROM → TO, trigger, function, DB write, and side effects.

---

## States that exist

```
Availability (accounts.availability):
  unverified · sellable · held · locked_2fa · offered · sold · quarantined

Disposition (accounts.disposition, only while quarantined):
  frozen · banned · dead · deleted · waiting · duplicate · NULL(set-aside)

Liveness (accounts.liveness):  unknown · alive · dead · banned
Booleans: twofa_present · twofa_wall ;  waiting_kind ∈ {sessions, twofa_reset, NULL}
```

---

## Diagram

```mermaid
stateDiagram-v2
    [*] --> UNVERIFIED : import (_create_account)
    UNVERIFIED --> SELLABLE : verify alive, no gap
    UNVERIFIED --> LOCKED_2FA : verify alive + cloud_password_gap
    UNVERIFIED --> QUAR_DEAD : verify dead (incl. twofa_wall)
    UNVERIFIED --> QUAR_BANNED : verify banned
    UNVERIFIED --> UNVERIFIED : unreachable (no demote) / undialable set-aside

    SELLABLE --> LOCKED_2FA : re-verify finds gap / park_gap_rows
    SELLABLE --> OFFERED : a run/hand-sale takes it
    SELLABLE --> QUAR_DEAD : re-verify dead
    SELLABLE --> HELD : operator holds
    HELD --> SELLABLE : release

    LOCKED_2FA --> WAITING_2FA : reset 'wait'/'retry' (cloud_password.park)
    LOCKED_2FA --> SELLABLE : reset 'ok'
    WAITING_2FA --> LOCKED_2FA : reset cancelled (twofa_present) 
    WAITING_2FA --> SELLABLE : reset 'ok' after re-ask
    WAITING_2FA --> QUAR_FROZEN : reset meets a frozen account

    OFFERED --> SOLD : settlement (terminal)
    OFFERED --> SELLABLE : run ends non-destructively
    OFFERED --> LOCKED_2FA : verdict NEEDS_2FA (selling.py:2820)
    OFFERED --> QUAR_FROZEN : verdict frozen/spam (outcomes)
    OFFERED --> QUAR_DUPLICATE : verdict duplicate (outcomes)

    QUAR_DEAD --> SELLABLE : later verify alive (D69 fate cleared)
    QUAR_DEAD --> LOCKED_2FA : later verify alive + gap (D69)
    SOLD --> QUAR_FROZEN : buyer refuses after hand-over (refuse_after_handover)
    SOLD --> [*]

    QUAR_WAITING_SESS --> SELLABLE : possession.sweep, day up
    SELLABLE --> QUAR_WAITING_SESS : shared account parked (possession)

    note right of QUAR_DEAD
      twofa_wall lands here (dead).
      No reset path. Dead tab.
    end note
    note right of WAITING_2FA
      quarantined + disposition=waiting
      + waiting_kind=twofa_reset
      2FA Waiting tab
    end note
```

`QUAR_*` = `availability=quarantined` with the named `disposition`. `WAITING_2FA`/`QUAR_WAITING_SESS` = `disposition=waiting` with `waiting_kind` `twofa_reset`/`sessions`.

---

## Transition table (verified)

| FROM | TO | Trigger | Function | DB write | Side effects |
|---|---|---|---|---|---|
| — | unverified | import a valid pair | `Importer._create_account` (`importing.py:1672`) | `accounts` insert; `AccountEvent(imported)` | `import_items`, vault store |
| unverified | sellable | verify alive, no gap | `verification.verify_account` → `record_verification` (`verification.py:553`) | `availability=sellable`, `liveness=alive`, `verify_result`, `last_verified_at` | enqueue conversation_scan |
| unverified/sellable | locked_2fa | verify alive + `cloud_password_gap` | `verification.py:459` + `record_verification` | `availability=locked_2fa` | `found_at_verification` → note + queue reset |
| unverified/sellable | quarantined·dead | verify dead (incl. wall) | `refuse_account` (`inventory.py:664`) | `availability=quarantined`, `disposition=dead`, note | pair kept in vault; `AccountEvent(quarantined)` |
| unverified/sellable | quarantined·banned | verify banned | `refuse_account` | `disposition=banned` | as above |
| any (alive dial) | unchanged | verify unreachable | `verification.py:390` | `verify_result=unreachable`, `unreachable_*` | enqueue `reproxy_and_verify` once |
| locked_2fa | quarantined·waiting(twofa_reset) | reset 'wait'/'retry' | `cloud_password.park` (`cloud_password.py:433`) | `disposition=waiting`, `waiting_kind=twofa_reset`, `waiting_until` | note |
| locked_2fa/waiting | sellable | reset 'ok' | `cloud_password.reset_task` (`cloud_password.py:326`) | `availability=sellable`, `twofa_present=0`, `twofa_password_enc=NULL` | re-verify enqueued; optional clear |
| waiting(twofa_reset) | (re-queue) | day arrives | `possession.sweep` (`possession.py:483`) | — | enqueue reset |
| sellable | offered | a run/hand-sale takes it | `selling` / `manual_sales` | `availability=offered` | offer row |
| offered | sold | settlement (only door) | `settlement.settle` (`settlement.py:545`) | `availability=sold`, `liveness=dead`, `sold_offer_id`, `disposition=NULL`, `held_reason=NULL` | sign-out; **note: `waiting_until`/`waiting_kind` NOT cleared — see main audit M1** |
| offered | locked_2fa | verdict NEEDS_2FA | `selling.py:2820` | `availability=locked_2fa` | outcomes note |
| sold | quarantined·frozen | buyer refuses after hand-over | `inventory.refuse_after_handover` (`inventory.py:444`) | `disposition=frozen` | note (the one non-settlement exit from sold) |
| quarantined·dead/banned | sellable/locked_2fa | later verify alive (D69) | `verification.py:472` | fate cleared | `consistency_sweep` queues these |
| quarantined·waiting(sessions) | sellable | day up | `possession.sweep` | `availability=sellable` | verify or end-sessions queued |

---

## Invariants the code enforces

- `sold` is **terminal**; `set_availability` refuses it as source or target (`inventory.py:373-376`). Only settlement, manual-sale, and `refuse_after_handover` touch it.
- `disposition` is non-NULL **only** while `quarantined`; any other target clears it (`inventory.py:385`).
- `waiting_until`/`waiting_kind` set **only** with a `waiting` disposition; every other `set_availability` clears them (`inventory.py:391-392`). **Exception (bug M1):** the sold path bypasses `set_availability`, so it does not clear them.
- `locked_2fa` and `waiting·twofa_reset` never overlap (different availability), so the 2FA Waiting count is a clean sum.
- `twofa_wall` never enters `cloud_password_gap`, so a wall session never reaches `locked_2fa` **as long as it verifies dead** (which it always does in practice). *(Latent gap if a wall row ever verified alive — see main audit; addressed by fix.)*
